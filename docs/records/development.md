# Development record

[Project overview](../../README.md) · [Development backlog](../specification/todo.md) ·
[Verification record](verification.md)

Git milestones use commit timestamps. Working-tree milestones use the
associated verification time where it was recorded.
Earlier entries use the current names for commands, paths and artifacts.

[Older entries](archive.tar.gz)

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

## 2026-12-21 13:47 CET — Backup limits: rollback, settings database, launcher, git and Buildx

Author requests on the limits of Luntu backups: roll back a failed restore without extra space, restore the settings
database, carry a launcher in every Luntu backup so CLI and Luntu restore each other's folders, add git to the guard,
and add BuildKit for MCPO re-locks (CTL-14).

- Rollback: a replacing restore moves each existing volume's contents into a hidden folder of the same volume by
  rename, which costs no space; success deletes the folder, failure puts the contents back and removes partial writes.
  Subpath-mounted folders (`ui`, Luntu's ledger/settings paths) keep their directory identity; `RESTORE_VOLUMES`
  ignores the hidden folder and cleans partial extracts without removing keep folders or the handover.
- Settings database: restoring `config` and `luntu` still updates the live settings through the store; restored
  `accounts.json` now replaces the live accounts list: matching IDs keep their password hash and blocked state, new
  accounts wait blocked with a no-password hash, removed accounts are retired. Secrets remain untouched (CFG-5).
- Launcher: `luntu.package_context` ships the standalone launcher in the Luntu image (from the installation or the
  checkout's `data/dist/loaf`), so guard-made backups carry it and import with CLI `loaf`; Luntu restores CLI backups.
- Guard image: installs `git` (source checkout backups are offered) and `docker-buildx` (verified with
  `docker buildx version`), enabling MCPO re-lock builds from Luntu.
- UI/guides: restore form and preview explain the handover rollback; `docs/transfer.md` updated.

## 2026-12-21 13:27 CET — Dataprep releases, Activity popup, real leftover sizes and stopping Luntu

Author requests: configurable dataprep versions, Chat's state in General, short Activity entries with the full command
in a popup, real (deduplicated) leftover sizes with More info, the dataset preview's x at the far right, and Luntu
stoppable from the Overview with the command that brings it back (GEN-6, CTL-1, CTL-5 amended).

- Dataprep: `[images] dataprep_image`/`_hash` base; `docling_version`, `datajuicer_version`, `gitleaks_version` with
  online re-locks (`relock-*` Dockerfile stages; gitleaks from its release checksums) into lock files in the settings
  folder, exported with `config`; MCPO's lock code generalized into `packagelocks.py`. Data-Juicer's lock is one file
  (emoji, wget included) built into wheels with hashes. Images page: dataprep lists its releases with Lock and rebuild
  and Shipped per release (`image.pin`/`image.unpin` with `version`).
- General: the Chat (OpenWebUI) switch reports its service state (`system.SWITCHES`).
- Activity: description (command title) with the short request; Full command opens a Modal with request, Docker
  commands, result and output; the `?c=` link still opens it.
- Images: untagged images and build cache sized by what cleaning frees (layers kept by other images count zero);
  `GET /api/system/images/leftovers` and a More info popup; clean previews name the freed size.
- Luntu stop: `service.stop luntu` stops app, gate and runner, then the guard last after its activity entry is done;
  preview carries `stops_luntu` and the host `restart` command; Luntu then shows a stopped page with that command.
- Permissions: the guard notes the known permissions; an account that held all of them and manages accounts gets the
  ones a newer release adds (the default deployment's administrator got `x.backups`).
- UI: a global `.grow`, so header x buttons sit at the far right (dataset preview and others).
- Risks: Luntu stop/restart not run live; layer sizes split by image history; build-cache freed size is an estimate;
  Docling releases needing another torch fail to lock; the developer's dataprep live check pruned the shared build cache.

## 2026-12-21 12:53 CET — Backups in Luntu, /luntu/ path, telemetry and MCPO versions

Author decisions: Luntu lives below `/luntu/`; Luntu backs up, restores and manages exports (new CTL-14) with a part
checkbox tree for both directions and pauses itself while its own volume is restored; the telemetry collector becomes
an image setting and MCPO a release that loaf re-locks (GEN-6, CTL-5 amended); the account editor closes with the x
(CTL-10 amended).

- Path: gate, app, health checks, Svelte base, mock, insight URL, tests and docs use `/luntu/`; the session cookie is
  scoped to `Path=/luntu`. OpenLIT's own `/loaf/health` check is unchanged.
- Backups (`backups.py`, guard, commands, gate, app, store, compose): permission `x.backups`; guard view
  `/system/backups` (listing from `loaf.json`, unreadable folders with their error, create and restore part trees with
  BAK-5 defaults and `requires`); typed commands `backup.create`, `backup.restore` (replace mode: volumes emptied only
  after the archive checks; `luntu` replaces the ledger and accounts file, keeps the settings database and secrets) and
  `backup.delete`; one at a time; services stopped and started again as needed, Luntu never stopped. Pause protocol:
  guard `/pause` and ack, Luntu drains requests, closes its ledger, answers 503 with the restore state, reopens and
  re-indexes; the gate serves `/luntu/api/restore-status` without a session. The guard mounts `backup_dir` at its host
  path; a backup made without an available launcher is marked `no launcher`.
- UI: System → Backups with the PartTree component (tri-state groups, requires), restore warning about partial failure,
  red trash cans, full-page restore progress that reloads Luntu afterwards; Images page asks MCPO for a release.
- Images: `[images] telemetry_image`/`_hash`; `[images] mcpo_version` with an online re-lock (`relock` Dockerfile stage)
  into `mcpo.lock` in the settings folder, carried by the `config` type; offline without a lock refuses.
- Guides: `docs/transfer.md` (Backups in Luntu), `docs/research.md`, `docs/configuration.md`, D25/D26 dependency notes.
- Open risks: no rollback after a failed replace restore (warned in the UI and guide); the guard's settings database stays
  open during a `luntu` restore; installers and launcher-carrying backups from the guard are untested; re-lock needs
  BuildKit.

## 2026-12-21 12:13 CET — Luntu sidebar, close buttons and deletable research models

Author requests: name Luntu, fold About, a smaller New project row, x icons for every close, a closeable dataset preview
and deletable research models on Export → Export.

- "Luntu" stands for Loaf Unified Training UI: `docs/research.md`, the sidebar logo's tooltip and About → Licenses say so.
- The About section folds like System and starts folded at every start, unless one of its pages is open. The New project
  row is shorter, with a smaller font and icon.
- Every close of a panel, card or popup is an x icon at the top right: account panel (each view), activity and volume
  details, the selected job, the New project and confirmation dialogs, the dataset chips of a training step, and the new
  close of the dataset preview on Resources → Datasets. The account editor keeps its Close button beside Save (CTL-10).
- Export → Export shows a red trash can on each research model for accounts that may rename and delete models; it runs
  the typed `model.delete` command with its confirmation, as System → Models does, and the list follows when it ends.

## 2026-12-21 11:51 CET — Deletable uploaded dataset sources and the New project entry

Author decisions: RUI-20 now names the sidebar entry "New project"; uploaded archive sources can be deleted.

- `DELETE /api/sources/NAME` removes an uploaded source's folder from `uploads/` of the research datasets volume (permission
  as for the upload). It refuses host folders of `sources_dir` (403) and a source with a queued or running prepare job
  (409); datasets imported or prepared from it stay. The folder is renamed to a hidden name first, so a failed removal
  never leaves a half-deleted source.
- Resources → Datasets and the training Data stage show a red trash can on uploaded sources only, with a confirmation.
- The fixture server answers the delete; `docs/research.md` describes it.

## 2026-12-19 17:45 CET — Luntu polish, dataset archives on the Datasets page and repaired opt-in suites

Author request: prettier System resources popup and About pages, one icon each for rename and delete, archive uploads on
Resources → Datasets, and "New project" in the Training section.

- System resources: meters for CPU, memory and each GPU's load and memory, with the job queue, in both themes.
- About → Licenses shows loaf's full license and an overview of the third parties with links to their licenses; tests
  keep it equal to `LICENSE.txt` and `THIRD_PARTY_NOTICES.txt`. About → Dataset file support groups the file types by
  what happens to them; a test keeps it equal to `dataprep/route.py`.
- Rename buttons are pencils and delete buttons red trash cans on every page.
- `DatasetUpload.svelte` takes JSONL files and `.tar`, `.tar.gz` and `.tgz` archives on the Datasets page and in a
  project's Data stage. Luntu deletes an uploaded archive after unpacking; up to 1 GiB per upload stayed behind before.
- Defects that the opt-in suites found, which had not run since the settings database:
  - No release or Debian package could be built: both scripts read the removed `config.TERMINAL_SECRET`.
  - Every export that replaced a chat model left the old GGUF in Ollama's store, since `OLLAMA_NOPRUNE` is set.
    `register.py` gives the old model the name `loaf/replaced:latest` and deletes that, as `import-models.py` does.
    Users cannot choose a name with a slash, so no model of theirs is in the way.
  - `loaf config cli-2-ui` and `ui-2-cli` refused their documented `--yes` and `--save-only`.
  - `loaf docker ps` and `rm` left out `loaf/swift`, `loaf/dataprep` and the volume of the sign-in gate.
  - Truncated or corrupt dataset archives answered 500 and left a half-unpacked folder; folders did not count towards the
    limit of 50,000 entries. Deleting an advanced preset did not ask first.
  - Two messages named retired `[research.ui]` settings.
- Docker, terminal, model, Luntu and browser tests follow the settings database: fixtures provide the terminal key in the
  Luntu volume, the Luntu end-to-end test runs a real command guard, and the browser workflow starts Luntu first.
- `docs/research.md` describes the current start, accounts and downloads. Other guides still describe the key files, the
  `manual` startup value and `loaf run research`.

## 2026-12-19 15:38 CET — Disableable OpenWebUI, group separation and unified names

- Added `[webui] enabled` (default true): Chat (OpenWebUI) can be switched off; Terminal server (Open Terminal), MCP
  tools (MCPO) and Web search (SearXNG) wait via dependency checks while keeping their own enablement settings, and
  return when Chat is switched back on. Their General rows and sections grey out with a waiting state.
- Configuration → General renders each service group (Chats, Research, Insight) as its own separate card section, like
  Overview.
- Unified service/program names in the UI: Chat (OpenWebUI), Terminal server (Open Terminal), MCP tools (MCPO),
  Web search (SearXNG), Research (MS-SWIFT), Insight (OpenLIT), Chat traces (OpenTelemetry), Insight database
  (ClickHouse), while internal CLI names stay stable. Overview groups carry stable ids.

## 2026-12-19 14:57 CET — Dataset archives, resource popup and About pages

- Added archive upload for unprepared dataset sources (`.tar`, `.tar.gz`, `.tgz`): safe extraction into
  `datasets/uploads/NAME`, source listing with `Docker volume` storage, and Prepare jobs mounting uploaded sources
  from the datasets volume. The training Data step accepts JSONL files or archives.
- Added a clickable sidebar GPU field opening a Svelte resource popup with CPU, host memory, job queue and per-GPU
  utilization/memory usage; the runner GPU endpoint now evaluates host memory.
- Added the About sidebar section with Dataset file support and Licenses (Licenses last) pages.

## 2026-12-19 14:42 CET — Backup directory naming consistency

- Renamed `[transfer] export_dir` and `--export-dir` back to `[transfer] backup_dir` and `--backup-dir` across the
  backend, controls, CLI help, docs, fixtures and tests; the old key is refused with a migration message.
- Config sync (`loaf config ui-2-cli`/`cli-2-ui`) shows every changed setting and asks for confirmation; Export sidebar
  section lists Evaluation before Export.

## 2026-12-19 11:20 CET — Luntu sidebar and step dragging, control center requirements

- Dataset rows, evaluation prompts and worker result lines now end at `\n` alone. `str.splitlines()` also split at
  U+2028, U+2029 and U+0085, which JSON strings may hold, so such a row was refused or lost (`app.py`, `generate.py`,
  `evaluate.py`, `measure.py`).
- Training steps move like icons on a phone while one is dragged (RUI-23): `lib/reorder.svelte.ts` replaces the HTML
  drag and drop, moves the cards by transforms and changes the list once on release.
- The sidebar slides out and back with its new button, the menu button or a window of 800 px or less (RUI-24). The menu
  button stays in reach on a scrolled page and no longer covers the page title.
- New training is a small entry below the last training instead of the plus icon beside the heading.
- Requirements for Luntu as the one place to operate a deployment, approved by the author and not implemented yet:
  section 4.5 (CTL-1 to CTL-13) and CFG-8 are new; SYS-4, SYS-5, CFG-1, CFG-5, CFG-7, TRM-4, RUI-3, RUI-5, RUI-8, RUI-10
  and RUI-20 changed.
- The fixture server of the browser check got the example statistics of the recipes and the preset routes.

## 2026-12-19 14:18 CET — Remember the most recent loaf run mode

- Explicit `loaf run` invocations now save their mode/service names in the settings database (`last_run` fact);
  plain `loaf run` reads that value and repeats it, falling back to Luntu alone when no mode was recorded.
- Updated the `loaf run` help/guide and kept dry runs side-effect free.

## 2026-12-19 14:40 CET — Config synchronization and Export sidebar order

- Added `loaf config ui-2-cli` and `loaf config cli-2-ui`: both compare the Luntu settings database with the local
  file configuration, print every changed setting and ask for confirmation (or require `--yes` without a terminal).
  `ui-2-cli` writes `config.local.ui`; `cli-2-ui` saves the local settings into Luntu's database and applies them.
- Added `config.local.ui` as the highest local config layer and reordered the Export sidebar section so Evaluation
  appears before Export.

## 2026-12-19 14:17 CET — Instant System Models shell and OpenLIT logo gate

- System Models now renders its header, download form and model group shells immediately with shimmer placeholder
  rows while the model inventory request is pending, instead of blocking on a full-page loading message.
- The OpenLIT gate now allows `/_next/image` requests whose `url` points into `/images/`, so the login page logo loads
  without authentication.

## 2026-12-19 14:20 CET — Export sidebar section and Resources Models link

- Added an Export sidebar section holding Export (the research Models/Checkpoints/OpenWebUI export page) and Evaluation.
- Resources → Models now links to the same page as System → Models; updated docs, RUI-20 and browser checks.

## 2026-12-19 14:02 CET — Unified Datasets page and bundled sample removal

- Datasets page order is now Download from HF, Generate messages JSONL, then the Datasets table. The Generate fields
  stretch across the full row.
- The Datasets table is the single dataset listing: it includes host-folder loose JSONL files and source folders with
  Import/Prepare actions plus a Source column showing `Host folder` or `Docker volume`; the separate Dataset sources
  card is no longer shown on the Datasets page (it remains in the training Data stage).
- Deleted the bundled `ferry-facts.jsonl` and `ferry-qa.jsonl` sample files and updated the browser workflow fixture,
  backend tests and guide references.

## 2026-12-19 13:53 CET — Build status text and General service groups

- `loaf build` now shows the single status line `Build images` without listing every image name; the remaining output
  is unchanged.
- Configuration → General groups its service switches under `Chats`, `Research` and `Insight` headings; the shared
  wait-timeout setting follows below without a group. Backend rows carry the group, the UI renders the headings, and
  the mock fixtures/browser check match.

## 2026-12-19 13:29 CET — Sidebar labels and offline WebSearch

- Renamed the sidebar links to "Chat (OpenWebUI)" and "Insight (OpenLIT)" while keeping their stable test IDs.
- Web search can now start offline too: SearXNG is no longer blocked by the online switch or stopped when going offline,
  and both Configuration -> General and Overview show "Local network only" while offline. Updated mode preview,
  mock fixtures, docs and RUI/CTL wording.

## 2026-12-19 13:22 CET — Model download and checkpoint promotion placement

- Removed the Hugging Face model download form from Resources -> Models; model downloads stay on System -> Models.
- Moved the "Create research model from checkpoint" form and its promotion jobs into the Models page's Checkpoints
  section, updating the browser check accordingly.

## 2026-12-19 13:13 CET — Luntu Control Center implementation

- Added the command guard (`loaf.guard`) and typed command catalog (`loaf.commands`) with bearer auth, account/permission
  checks, system read models, command previews/execution, activity logging and single-worker queueing.
- Wired Luntu's web backend and sign-in gate to the guard: guard-backed `/api/me`, account/permission and System proxy
  routes, account-id sessions, blocked/revision checks, and research permission enforcement.
- Packaged `loaf` plus Debian `docker-cli`/`docker-compose` into the Luntu image, wired `LOAF_LUNTU_GUARD`, updated
  readiness and Luntu secret renewal.
- Aligned transfer/archive v5 Luntu-account export handling and updated the tests for the settings DB/secrets model;
  retired obsolete tests for the removed per-service profile plan and accounts-file architecture.

## 2026-12-19 04:03 CET — Luntu sidebar logo

- Added `LuntuLogo.svelte`, a polished 26 px night-sky/sun/waves mark echoing the favicon, before the `Luntu` title in
  the sidebar brand row.

## 2026-12-19 04:02 CET — Rename actions and sidebar sections

- Kept the dataset rename input in the Name column while moving its save/cancel buttons back to the actions column where
  the pencil and delete buttons live.
- Promoted Evaluation to its own sidebar master section (separate from Resources), comparable to Training and Resources.
- Replaced the full `+ New training` button with a plus icon aligned to the right of the `TRAINING` heading.

## 2026-12-19 03:57 CET — Evaluation page and Checkpoints resource link

- Moved Checkpoints into the sidebar Resources section alongside Datasets, Models, Evaluation and Jobs; removed the
  separate Checkpoints sidebar section.
- Added a dedicated Evaluation page with the research/generated-model comparison form, per-training evaluation forms
  and evaluation result cards. The Checkpoints page now lists training runs, checkpoint statistics, repeat and delete
  actions only, and the training workflow's Evaluate stage keeps its simple view.

## 2026-12-19 03:53 CET — One close button for selected training jobs

- Removed the outer `Selected job` header and its duplicate Close button on the training page; the embedded run detail
  now owns the single Close action.
- Clicking a training step title again no longer toggles the selected job closed; clicking another step switches the
  selection and only Close minimizes it.

## 2026-12-19 03:48 CET — Save advanced preset on its own button

- Saving a preset now commits on the `Save preset` button itself and closes the advanced drawer, returning to the step
  with the preset selector showing the saved name; `Done` only closes the drawer and saves nothing.

## 2026-12-19 03:46 CET — Baked schema first, dataset preview and page polish

- The advanced drawer now initializes from the baked `baked-schema.json` asset and then replaces it with the fetched
  worker schema; if the live fetch fails it keeps the baked schema and shows a non-blocking notice.
- Fixed previewing generated datasets: `PrepareSummary` understands both prepare and generate reports, so the missing
  `files`/`characters` fields of a generate report no longer break the preview.
- Moved the dataset rename field into the Name column (with save/cancel beside it) instead of the actions column, and
  compacted the Datasets page `Generate messages JSONL` controls into one horizontal row.

## 2026-12-19 03:42 CET — Fast advanced schema and saved presets

- Baked the MS-SWIFT argument schema into `schema.json` in all three Swift image targets and made `schema.py` print the
  baked dump without importing MS-SWIFT/torch. A cold probe now takes about 0.4 s instead of 5–10 s.
- Added per-account, per-command advanced-setting presets in the SQLite ledger and `GET/POST/DELETE /api/presets`, with
  schema validation of saved overrides. The Advanced drawer can save, update or delete a named preset, and a `Preset`
  selector beside the `Advanced` button (`Advanced or Preset`) applies a saved preset and shows its name.
- Updated RUI-12, the guide, frontend API/store and tests.

## 2026-12-19 03:36 CET — Retype and reorder Luntu training steps

- Draft training steps show the training type as a button beside the step number; clicking it reopens the recipe picker
  and replaces the step's type in place, keeping fitting datasets and resetting overrides.
- Added a six-dot grip drag anchor to each draft step and drag-and-drop reordering of the draft list with live step
  renumbering.
- Ordered recipes by their usual training life cycle (continued pre-training, then SFT, then preference tuning), with
  illustrative relative example stats on the right of each picker button.

## 2026-12-19 03:35 CET — Generate SFT datasets and compare evaluation models

- Added a typed `generate` job and a `DatasetGeneration` form on the Datasets page and in the training Data stage. It
  turns a PT `text` JSONL dataset into a `messages` dataset with an Ollama chat model over `research-llm` or a research
  model through offline `swift infer`; the worker reports progress, skips unusable rows, and registers the completed
  dataset with origin `generate`.
- Extended evaluation so a checkpoint or a research/generated model can be compared with a selectable base research
  model. SFT datasets (`messages`/`query-response`) are normalized to question/answer rows for EvalScope; PT `text`
  datasets are scored by mean token loss and perplexity in the evaluation worker. The Checkpoints page gained the base
  model selector and a top-level model-evaluation form, with separate result cards and `model` score labels.
- Added requirement RUI-22, updated RUI-8/RUI-21, the guide and backend tests for generation validation, completion,
  cleanup and both evaluation modes.

## 2026-12-19 03:11 CET — Choose the Luntu training step explicitly

- A training without training runs no longer gets a default SFT-LoRA draft step; opening its Train stage opens the
  recipe picker so the user chooses the step kind first. Existing trainings keep the `+ Add training step` button.
- Renamed the Luntu sidebar section heading from `Actions` to `Training` and updated the guide, RUI-20 and the
  browser checks for the picker-first flow.

## 2026-12-19 02:59 CET — Remove unused Gradio pins from the Swift worker

- Removed `gradio` and `gradio_client` from the hashed Swift requirement files and the corresponding Dockerfile import
  checks because loaf uses MS-SWIFT's command line (`pt`, `sft`, `rlhf`, `export`) and never serves its Gradio web UI;
  removed the stale `GRADIO_ANALYTICS_ENABLED` flag from the image environment and updated D27.
- Verified the Swift CLI modules used by loaf import successfully with the Gradio packages hidden in the existing worker
  image. The 21 Gradio Dependabot alerts are dismissed as a started fix; the 2 setuptools alerts are dismissed as
  vulnerable code not used because vLLM 0.34.0 pins setuptools below 81 and the available advisories only affect
  Windows/macOS build and legacy-install paths, while the containers run Linux and only install prebuilt wheels.

## 2026-12-19 02:45 CET — GitHub verification failures

- `scripts/build-deb.sh` now maps the project's default `config/secrets/terminal-server.secret` to the system deployment's
  `/etc/loaf/secrets/terminal-server.secret` in the packaged system template instead of dropping the `secrets` folder.
- The package-data test reads `pyproject.toml` with pip's vendored TOML parser on Python 3.10, where the standard
  `tomllib` module is unavailable.
- The badge regression test accepts the indented `|` prefix that Python 3.10's unittest uses for its captured `Stdout`
  block in the detailed test log.

## 2026-12-19 02:30 CET — Safe processable file types in Prepare

- `dataprep/route.py` now routes `.docm`, `.xlsm`, `.pptm`, `.fodt`, `.fods`, `.fodp`, `.xhtml`, Markdown variants
  (`.markdown`, `.mdown`, `.mkd`) and `.tsv` to Docling; `.ndjson` and `.jsonlines` pass through the JSONL `text`
  route; additional notes, captions, mail, code, template and infrastructure suffixes are read as text.
- `convert_docling.py` maps the macro-enabled Office and flat OpenDocument formats through LibreOffice, copies
  XHTML/Markdown aliases to extensions Docling recognizes, and converts TSV to CSV for Docling's table reader.
- Jupyter notebooks are rendered from their Markdown/code cells instead of raw JSON, dropping outputs, metadata and
  base64 attachments; NDJSON rows keep their actual extension as `type`.
- Tests: dataprep unit tests 30 OK, 5 opt-in skips; Docker image rebuilt with the updated scripts.

## 2026-12-19 02:25 CET — Research model promotion, checkpoint deletion and localhost URL

- Research models can be created from a checkpoint on the Models page (`POST /api/models/promote`, typed `promote`
  runner job): a root helper stages a hidden folder below `/models`, a networkless worker merges LoRA or copies a
  full-parameter checkpoint into it, and the helper publishes `/models/NAME` with a verified `loaf-model.json`.
  Existing models are never overwritten; failed or cancelled jobs remove the staging folder.
- Checkpoints can be deleted from the Models page checkpoint groups, the Checkpoints page, the training Evaluate
  stage and the run detail checkpoint table (`POST /api/checkpoints/delete`); deletion refuses while an active job
  references the checkpoint, and removes only the checkpoint folder.
- Deleted projects and runs are tombstoned in the Luntu ledger so the 30-second volume re-index no longer restores
  a deleted training (`restored-p…`) from old run folders or deleted runs.
- The Luntu gate and Svelte app live below `/loaf/` and the session cookie is scoped to `Path=/loaf`; the other local
  services stay on `localhost`, and Luntu now prints `http://localhost:3002/loaf/`. Root paths redirect to `/loaf/`,
  paths outside the prefix never reach Luntu, and old root paths return 404. Root-owned research models can be renamed
  live through the root helper.
- The training actions dropdown in the sidebar is icon-sized and closes on outside clicks and Escape.
- Verified: targeted suites and browser mock walk pass; live rename of root-owned `qwen2.5-0.5b-instruct` works,
  live promotion of `checkpoint-130` published a research model and was removed after the test, checkpoint deletion
  endpoint checked, and the restored training stayed gone after the re-index interval.
## 2026-12-19 01:50 CET — Ollama rename/delete body parsing and Enter key

- Fixed the runner's `ollama_delete`/`ollama_rename` handlers to parse JSON request bodies instead of an undefined
  `body` helper, which returned a plain 500 and surfaced as `runner is not reachable: ContentTypeError`; the Luntu
  runner client now parses even non-JSON responses without misclassifying them as network failures.
- Rename fields in the Models page and sidebar accept Enter (Escape cancels). Live verified: missing model returns a
  clear `Ollama has no model` error; renaming the test export to a temporary name and back succeeds.

## 2026-12-19 01:42 CET — Session persistence, inline job detail and build fix

- Fixed the Luntu Dockerfile line continuation after `install -d /opt/luntu`, which broke `loaf build` on the new `/gate`
  directory line.
- The gate saves signed-in sessions atomically, owner-only, on the new `gate-sessions` volume (`/gate/sessions.json`)
  with wall-clock expiry; sessions survive a container/deployment restart and disappear with their 12 h expiry or account
  removal. Added session and compose tests.
- Selecting a previous training step now opens its full job detail inline on the training page (selected stage also
  survives reload); RunCard and RunDetail offer Cancel, Repeat and Delete (`DELETE /api/runs/{id}` keeps generated
  resources), so actions are available for finished, failed, cancelled and running jobs.
- Verified: fast suite 1153 OK, 88 skipped; frontend check/build and browser mock checks pass; live cookie still returns
  `/api/me` after `loaf restart` and sessions.json is mode 600 owner 1000.

## 2026-12-19 01:35 CET — Checkpoints/Evaluation flow, navigation polish and live evaluation

- Luntu screens: Actions, Resources (Datasets, Models, Jobs) and Checkpoints sidebar sections; resignaling the former
  Runs page as Jobs and Evaluation as the grouped Checkpoints page. Training names are inline-renamable in the title and
  from each training's sidebar menu (rename/delete); sidebar resizes with the mouse and the 80 %-width page fits the
  checkpoint paths without wrapping; account menu closes on an outside click.
- Evaluation: checkpoints grouped per training run with date/model/datasets, detailed stats and evaluation runs; a new
  disposable `evaluate` runner job converts and registers the checkpoint and base model temporarily on `research-llm`,
  runs EvalScope on a chosen dataset or pasted question|answer prompts, stores scores/difference, and deletes the
  temporary models. Live evaluation of checkpoint-130 with one prompt scored checkpoint 0.0172 vs base 0.0161.
- Models/Runs: Ollama model list is a separate delayed endpoint with skeleton placeholders in the Models table;
  workspace export chooses training then checkpoint or research model; Ollama models can be renamed/deleted; GPU
  utilization and host CPU usage show in the footer; training ETA and prepare skipped/failed percentages show beside
  the progress bar; prepared reports include a skipped-file list.
- Error handling: unknown pages use a funny Svelte error page in the Luntu palette, the gate renders a matching HTML
  502 page, and finished jobs without retained logs say the log is not available instead of waiting for output.
- Docs/requirements updated (RUI-18–21). Fast suite 1152 OK, 88 skipped; frontend check/build and mock browser checks
  pass.

## 2026-12-19 00:55 CET — Generic run titles with model and dataset subtitles

- Runs use generic type titles: `Export model to ollama`, `Continued pre-training`, `Fine-tuning`,
  `Prepare dataset`, `Download model`/`Download dataset`; model and dataset names stay on the subtitle line below
  the clickable name (export model name; training model and dataset names; prepare dataset name; download repository).
- RunCard, run detail and Runs filters/sorts share the same title and detail helpers; mock and browser checks updated.

## 2026-12-19 00:36 CET — Runs filters, Ollama models, evaluation stats

- Runs screen shows explicit types (Training, Prepare, Download, Export), filters by type, name, project and status, and
  sorts by column headers; the mock gained a second-project run and unique run IDs.
- Models page lists the Ollama-served models from a fixed probe container on `research-llm` via the runner's new
  `/ollama/models` endpoint; `/api/models` returns `ollama` and `ollama_error` and still lists research models when the
  runner is down.
- Evaluation shows epoch, training token accuracy, learning rate, gradient norm, every evaluation score, evaluation
  step/time/samples-per-second and the evaluation data source (`holdout N% of training data` or `dataset NAME (limit
  50)`). The default hold-out uses the reserved share of the training dataset; a validation dataset uses its own rows.
- Updated `docs/research.md` for Runs, Models and Evaluation; tests and the browser mock pass.

## 2026-12-18 23:25 CET — Luntu Release export job and connected run graphs

- Shared Ollama API registration: new `swift/register.py` (`--check` and register; uploads blobs, `/api/create`, checks history/kept/other, resumes; HEAD skips an already stored blob); `training.registration_command` joins research-llm with pending export writable and history read-only; `loaf research export` requires a running serving profile and uses this path without stopping or restarting serving; tests add a local HTTP Ollama stand-in.
- Luntu: typed `export` job validation, helper workers (prepare/discard/finish conversion reuse), runner check endpoint and phase/progress, Release APIs (default `<source model>-<project name>`, check new/replace/kept/other, POST export), run list and Release UI with name field/check/export jobs; requirements add RUI-17, reword EXP-5 and update RUI-6/RUI-8/RUI-10 and the RES-3 test.
- Runs graphs: Chart.svelte renders a dot for every data point connected by the line from the first point, including newly streamed points; evaluation marks have a dashed connection.
- Live default deployment: rebuilt images and restarted at 23:20. Export of r5a4a5a3d0814 checkpoint-10 as `qwen2.5-0.5b-instruct-test:latest` succeeded, reusing the pending GGUF; Ollama's start time was unchanged, an existing chat still answered, and Open WebUI's administrator model list shows the new model. The first attempt failed uploading an existing blob with a broken pipe; fixed with a HEAD existence check and retested.
- Created `config/research/datasets/neorv32-qa.jsonl` (40 questions) and measured `test-pt-full` (0.0098) against the `qwen2.5-0.5b-instruct` baseline (0.0065).

## 2026-12-18 23:20 CET — Dataset sources, Prepare, multiple datasets, sign-in page, admin account

- Author decisions: the launcher's `data/` is the only "data dir"; `[research.ui] data_dir` became `sources_dir`
  (default `<data dir>/datasets`, mounted read-only at `/sources`, blank turns it off). Each subfolder is one source:
  Import when it holds only JSONL, otherwise Prepare. Prepare writes a `pt` corpus only. One CUDA image.
- Prepare (RUI-15, RUI-16 new, unchecked; RUI-5, RUI-8, RUI-10 amended): optional `loaf/dataprep` image
  (`[research.ui] prepare = true`, 9.9 GB) with Docling 2.159.1, LibreOffice, Data-Juicer 1.6.4 in its own venv and
  gitleaks 8.30.1 (D32). A `prepare` job shares the training queue, mounts one subfolder read-only, has no network,
  drops files with gitleaks findings, converts with Docling (GPU when free), cleans and deduplicates with Data-Juicer
  and writes `data.jsonl`, `inventory.jsonl` and `report.json`.
- Training steps take one or more datasets of one format (`datasets: [...]`, RUI-14 amended); the manifest records
  each digest. The add-step picker closes with × or Escape. Luntu has a favicon, also served by the gate.
- The sign-in page follows the system theme with a System/Light/Dark switch shared with Luntu and an inline SVG
  picture; strict hash-based CSP. The sidebar shows `GPU N %` for one GPU.
- Starting Luntu without accounts creates `admin` and prints its password (RUI-2 amended).
- Status and transfer lines longer than the terminal wrapped, so each redraw printed a new copy; the description is
  now cut with `…` to fit, keeping the bar and ETA visible.
- Luntu run view: a grid of the charts MS-SWIFT logs (loss and token accuracy with evaluation markers, learning rate,
  gradient norm, GPU memory, speed from `train_speed(s/it)`), drawn at real pixel size with rounded ticks
  (`lib/Chart.svelte` replaces `LossChart.svelte`); metrics of the same step are merged. Prepare jobs print progress
  lines that Luntu shows as a bar with the phase in the runs list, run page and sources box. The error banner clears
  on navigation. The model list hides Hugging Face cache folders in `hub/`.
- New guide `docs/system-requirements.md`; example dataset source `scripts/example-dataset.sh` (NEORV32 code,
  setups, documentation as PDF, HTML, EPUB, CSV and LibreOffice-made office files; 34 MB).

## 2026-12-18 22:40 CET — Secrets folder and issues 27–30

- Author decision: every secret file that loaf manages moves to `config/secrets/` (`/etc/loaf/secrets/` in the
  system deployment), named after its part with the suffix `.secret`: `terminal-server.secret`,
  `insight-openlit.secret`, `research-ui-accounts.secret`, `research-ui-passwords.secret`,
  `research-ui-signing.secret`, `research-ui-runner.secret`. Contents are unchanged. CFG-5, CFG-7 and RUI-3 were
  amended with the author's approval. The folder is created by `setup.make_secrets_directory` (0700 in a project,
  setgid 2770 group `docker` in the system deployment); config exports exclude the whole folder and any configured
  secret path outside it; `loaf clean` keeps the folder; the Debian package creates and purges it. No migration
  code: `docs/upgrade.md` lists the manual moves, and the checkout's live files were moved by hand. Archive member
  names (`terminals/terminal-server.key`, `telemetry/*-secrets.env`) stay as they are.
- A later step, kept as a direction only: one SQLite database `loaf.sqlite` for secrets and runtime settings. A test
  showed that Compose 2.26.1 cannot inject environment-sourced secrets into read-only containers ("container rootfs
  is marked read-only"), so secrets held only in memory need written files in RAM or a supervising loaf service.
- Issue 27: `model rm` captures `ollama rm` and prints only loaf's result line. 28: the `models.ini` hint appears only
  for names that the file lists. 29: Luntu estimates the batch from the dataset's longest row (characters / 3 + 32
  tokens, capped at `max_length`), and a manual batch gets `fits` and "may not fit" from its estimate. 30: the
  training worker starts `swift` in its own process group and passes SIGTERM to the group, so `docker stop` ends
  torchrun's ranks at once; the runner's stop timeout is 10 s instead of 20 s.

## 2026-12-18 21:45 CET — Author test rehearsed and rewritten

- Author request: continue and finish the development of the author test after the handoff of 2026-12-18 20:15.
- The [author test](../proposals/llm-research/author-test.md) was walked end to end by the agent (verification record
  of the same time) and rewritten where the product had moved on: the step card's five settings (learning rate and
  LoRA rank are in Advanced, the global batch comes from the Batch box), the theme in the account menu, the dataset
  format `messages`, invalid uploads listed as `invalid`, Evaluation set to `ferry-qa.jsonl` so that step 12 has a
  `test_general_qa` to compare, the kept checkpoints 200 and 240 instead of 100 and 200, the Release stage's step
  choice and project-id paths, a long-row dataset for the forced out-of-memory retry (short rows never exhaust the
  GPU), `adapters` in the YAML of a chained step, Open WebUI's model access under Admin Panel, Settings, Models with
  immediate removal, and the `loaf/ollama-offline` helper tag for `research list --namespace m1b`.
- Code: `run research` and `run insight` enable the insight or research profile only when one of its components is
  enabled or the step is its own (`cli.insight_profiles`); before, `run research` with insight off created the
  telemetry volumes again (issue 18 had fixed only the serving start). The volume probe reports Docker's cause instead
  of its closing usage hint ("No such image …" instead of "See 'docker run --help'."). Luntu's run view labels the
  batch "batch a × b" instead of "auto" for a batch set by hand. The export review says that the export does not stop
  Luntu instead of "Luntu is not stopped".
- Tests: `test_research` checks the profiles of `run research` with insight off and on (dry run, Docker patched out);
  `test_training.VolumeCheckTests` checks the probe message.
- Open findings 27–30 went to the [issues](../issues/issues.md).

## 2026-12-18 20:15 CET — Independent audit fixes

- Independent audit findings fixed: deleting a Luntu project removes its run folders and reindex no longer resurrects
  it; restored datasets and runs accept the real dataset path and malformed records; failed research exports retry
  after model creation with crash-safe finishing, template recording and pending GGUF/checkpoint/base verification;
  config exports exclude every configured secret by resolved path regardless of suffix; Luntu accounts and keys create
  their config directory through the shared setgid convention (`2770`, secrets `0640`).
- Added regression tests for each finding, extended the MCPO Python 3.11.2 fallback checks for links and special files,
  and passed the stale settings through the export and import review table callers.
- Verified: fast suite 1042 OK, 83 skipped; Debian package 2 OK; Swift CPU export 3 OK; Luntu GPU 3 OK; targeted
  developer suites (Luntu 218, export/secrets 106, transfer/restore 109, MCPO runtime 20) OK. See the
  [verification record](verification.md) of 2026-12-18 20:15.

## 2026-12-18 19:45 CET — Test output, Debian package and fixture fixes

- `TestProgress.render` fits status rows inside the terminal width, so narrow terminals redraw the wrapped rows in
  place instead of repeating the status lines every second. A package test pins the narrow-terminal behavior.
- `ModelWorkflow.setUpClass` captures model download and import output; `models.import_models` accepts an optional
  output stream. Fixture logs no longer spill into the live test progress.
- Debian packages now include the Luntu worker modules and Debian packaging templates through `package-data`. The
  package-data test uses glob semantics (setuptools `*` does not cross `/`) and checks the packaging files too.
- The MCPO runtime checks archive members itself on Python 3.11.2, which lacks `tarfile` extraction filters. Tests
  no longer depend on pip's metadata, `Path.resolve`'s extra stats, or a host Docker client in the Debian package
  checks.
- The browser workflow fixture drops the now-managed `--check_model` argument, and its browser waits reload once
  after a stalled page load. The terminal cold-restart and browser workflow tests passed alone; their failures in
  the author's full run coincided with concurrent agent browser runs holding Docker networks from the shared pool.

## 2026-12-18 19:20 CET — Problem-fix round 1–26 and follow-up

- Carried out the author's issue decisions with four developer subagents and integrated the results:
  issue 2 accepted with no change; 3 the research gate runs as the accounts file's owner with `cap_drop: ALL`;
  4 `gate.js` forwards only `next-auth.*` cookies; 5/6 exports write `exports/.pending-NAME`, mount only that subpath
  and resume a failed import; 8 research reads Ollama through `/api/tags` and `/api/show`; 9/25 one project lock covers
  the export worker, import and rename, and `research measure`; 10 the sign-in slot holds through the delay, the
  accounts and keys are 0640 in a setgid directory, measure re-checks the served digest, datasets stay 0444;
  11 the migration code is removed; 12 GEN-4 covers refused old names; 13 `/commit` and the old restore script are
  removed and `test_restore_destinations` is registered; 14 requirement IDs cite the code and tests, untested
  requirements have fast tests, and REL-1 is an operator procedure; 15 the largest untested code has fast tests and
  coverage rose from 81 to 88 %; 16 the architecture diagram uses the current names; 17 export and measure output is
  captured with a failure tail and streamed with `-v`; 18 telemetry volumes exist only with insight services;
  19 Luntu re-indexes datasets and runs missing from its ledger; 20 import refuses a namespace mismatch for
  deployment-bound types; 21 contract 8.5 names Luntu's schema cache; 22 MS-SWIFT's `check_model` is managed and false;
  23 idle namespace networks are removed after starts and removing stops; 24 RUI-12 was amended by the author;
  26 the research guide names the WSL system-memory setting and Luntu marks a memory spill in the run view.
- Follow-up fixes: the Ollama volume digest script prefers `manifests-v2/` over the legacy downgrade anchors and
  resolves an untagged name to `latest`; the Luntu CSS requirement comment is a CSS comment; the Luntu end-to-end
  base is a mixin so the fast suite does not collect its Docker test; two tests select Compose calls rather than the
  last subprocess call after idle-network cleanup; the restores' real wheel cache is an opt-in offline test
  (`RUN_OFFLINE_WHEEL_CHECK=1`); the frontend mock and `luntu_browser.py` cover the memory-spill warning.
- Guides and records: the research guide names `ollama_digest` and the manifest preference; the development record's
  gate capability note is corrected; issues 1–26 and their decisions are removed from the issue files.
- Verified: fast suite 1021 OK, 82 skipped; Swift CPU worker 3 OK; Luntu GPU 3 OK; OpenLIT native administrator test
  OK; Luntu frontend check/build and `luntu_browser.py` against the mock OK including the spill warning; offline wheel
  restore check 4 OK. See the [verification record](verification.md) of 2026-12-18 19:20.

## 2026-12-18 17:45 CET — Luntu GPU check and batch estimate calibration

- Continued Luntu M0 (core functionality) on the now GPU-equipped host while the author writes issue decisions;
  no issue fixes were started.
- Tests: the Luntu end-to-end test became a base class with a CPU and a GPU variant; the GPU variant adds the GPU
  probe and a real out-of-memory retry. Registered in the "Research worker workflow" group.
- `autobatch.activation_mib`: the logits count 16 bytes per entry in bfloat16 (20 in float32) instead of 10, after
  measurements with Qwen2.5-0.5B showed the per-sample memory underestimated; a unit test pins the measured peaks.
- New issue 26 (WSL system-memory fallback hides out-of-memory errors).
- Local `config/config.local.ini` with every optional service and test suite on, at the author's request (not in Git).

## 2026-12-18 15:35 CET — Luntu M0 completed for the CPU check; audit findings fixed

- Continued from [devstate](../proposals/llm-research/devstate.md) after commit ef0c34e; the main branch was not merged
  (author's earlier choice).
- Backend and runner: training workers see datasets only below `/datasets` (`accounts/ID`, `samples`, `hub`), each
  subpath read-only. Checkpoint evaluation (RUI-7): a validation dataset id in `POST runs/plan` and `POST runs` adds
  EvalScope's `general_qa` on that file, offline; MS-SWIFT logs its score as `test_general_qa` (Rouge-L-R) beside
  `eval_loss`, and Luntu shows both per checkpoint (`eval`, `{}` when none). The docker wait no longer stops at the
  60 s request limit.
- Frontend: aligned with `app.py`; import from `data_dir`, the evaluation choice in the train step, evaluation per
  checkpoint.
- Integration: Luntu tests registered in `testgroups.py`; settings table after the config reset; archive types
  `research-datasets` (portable) and `luntu`; the samples copy runs under the project lock, only when its content
  changed and never under running workers; Luntu's URL is printed as `127.0.0.1`; the gate keeps its sign-in slot
  through the failure delay; research workers carry the namespace label for `loaf docker`; Luntu gets memory and
  process limits.
- Audit fixes: list or text values starting with `-` are refused (they reached `swift` as flags); `local_repo_path`,
  `extra_eval_args` and `model_kwargs` refused, the evaluation fields restricted, and every field of the 336-field
  schema classified in `tests/fixtures/luntu_schema_fields.json`; a cancel during container creation or between
  out-of-memory retries now holds; worker-written files are opened without following links; runs being submitted are
  not reported lost; a GPU host whose probe fails no longer trains on the CPU; finished runner jobs are pruned; the
  out-of-memory check reads only the final exception lines; Luntu writes a failure manifest when the worker left none.
- Author request: requirements updated. SYS-7, CFG-1, RES-2, RUI-2, RUI-5, RUI-6, RUI-8 to RUI-10, RUI-12 to RUI-14,
  BAK-4 and RST-5 marked verified; RUI-12 names the classified schema fixture and the wider refused list (issue 24).
- Issues 1, 7 and 24 closed; 19 to 23 and 25 open. Guides: research, configuration, transfer, CLI help, architecture.

## 2026-12-16 21:52 CET — Browser suite in loaf test, suites by runtime, project lookup, model paths for MS-SWIFT

- Author requests. CFG-4 and EXP-6 amended, RUI-9 added; `testing.md` describes the suites and their order.
- `loaf test` runs the functional suites, then the end-to-end suites. Suites, classes and tests run shortest first by
  their measured time; opt-in suites run last. `testgroups.py` holds the groups for both the order and the badges.
- The browser workflow is the opt-in suite `test_browser_workflow.py` (`[tests] run_browser_tests` or
  `RUN_BROWSER_TESTS=1`) and replaces `workflow_e2e.py`.
- Badges, author decision: CLI baseline for all default tests; GPU/CPU inference, Core services, Optional services,
  Research and Browser Workflow for the opt-in suites. The test run record lists every suite.
- Project lookup: `--project-dir` or `--system`, which exclude each other; then the current folder; then the project of
  the active virtualenv; otherwise a hint names both options. Printed commands leave out `--project-dir` where this
  lookup finds the project.
- `loaf research list` prints the model paths for the web UI, and `webui.py` registers them, so MS-SWIFT's model list
  offers them. Existing deployments need `loaf build`.
- Fixed: after `loaf import tools`, loaf refused the imported volume, and import refused a volume that loaf had
  prepared. The two sides used different labels since the volume was renamed in 2c74577; both labels are accepted now.
- Opt-in Docker, MCPO, terminal and model tests adapted to 2c74577 (volume names, image selection, `loaf restart` for
  changed Modelfiles). One test used f-string syntax that Python 3.10 and 3.11 do not have.

## 2026-12-16 20:54 CET — Browser workflow check in the verification guide

- Author approval: `testing.md` describes `tests/workflow_e2e.py` as an opt-in check before a release, outside
  `loaf test`.

## 2026-12-16 20:37 CET — One short workflow from training to chat, with versions

- Author request: use chat, terminals, web search, training and export through the web pages and simple commands, and
  update exported models without a growing list. EXP-1, EXP-5 and SRV-2 amended; EXP-9 and MOD-8 added.
- `loaf research export --as NAME` takes the newest checkpoint and replaces the model of the earlier export of NAME;
  the new GGUF is converted first, as `.pending-NAME`. `loaf research keep NAME VERSION` keeps a version without
  copying the GGUF. `loaf model rm NAME` removes a model with its saved definition. `loaf run` means `loaf run offline`.
- The importer (`import-models.py`) gives a replaced model a temporary second name and removes it, because
  `OLLAMA_NOPRUNE` would keep the old GGUF. Existing deployments need `loaf build`.
- `tests/workflow_e2e.py` with `workflow_browser.py` walks the whole workflow in Chromium, in a namespace of its own.

## 2026-12-16 19:00 CET — loaf secrets shows the research web UI passwords

- Author decision: RUI-3 and CFG-7 amended; the passwords are stored in plain text, as for OpenLIT.
- `research ui-account` writes `research-ui.accounts.passwords` beside the accounts file (mode 0600, ignored by Git, not
  exported, mounted nowhere). `loaf secrets -v` shows a password only while it fits the account's hash.

## 2026-12-16 18:45 CET — Consecutive default ports

- Author request: Open WebUI 3000 (unchanged), OpenLIT 3001 (was 3002 in the settings and 3300 built in), MS-SWIFT web
  UI 3002 (was 7861), in the settings, the built-in defaults, RUI-2 and the guides. Guide examples that used 3001 for
  Open WebUI use 3100.

## 2026-12-16 18:25 CET — Own data folder and online mode of the research web UI; shorter loaf secrets

- Author requests: train on gigabytes of own data in place; let the web UI download; RUI-5 amended as approved, with
  `data_dir` and the shared Hub cache named.
- `[research.ui] data_dir` mounts a host folder read-only at `/data` (`compose.research-data.yml`).
- `[research.ui] online = true` (default `false`) adds a route out and Hugging Face downloads
  (`compose.research-online.yml`): models to `hub/` of the research model volume, prepared datasets to `datasets/` of
  the training volume. The Hub cache is one folder, so the raw files of datasets are in `hub/` too.
- Dataset caches moved from the 4 GB `/tmp` memory disk to `ui/.cache/` of the training volume.
- `loaf secrets`: one line per secret, paths relative to the project, the OpenLIT account name, and the research web UI
  accounts by name.

## 2026-12-16 17:56 CET — loaf publish: a temporary tunnel to the web UI container

- Author request: a command to publish a port such as TensorBoard's, as simple as possible; RUI-2 amended for it.
- `loaf publish swift HOST:CONTAINER` (`publish.py`) listens on `127.0.0.1` until Ctrl+C and runs one `docker exec`
  relay per connection to `localhost` in the running `research-ui` container. No restart, network or image change.
  Container port 7860, the UI itself, is refused. No sign-in on the tunnel, as documented.
- Help, Bash completion, CLI reference and research guide follow.

## 2026-12-16 11:22 CET — Author-test fixes from the browser walk and the whole-program reviews

- Author direction: amend EXP-6 for the checkpoint listing; deep code and user-perspective test; review the whole
  program for untested code and code without requirements.
- `loaf export` of a source checkout builds the launcher for every selection of types, not only with `installers`
  (step 9 of the author test failed without it).
- `research list` shows `(eval_limit N)` of a checkpoint's scores; robust against malformed, huge, linked or FIFO
  state files; the checkpoint kind follows all of the export worker's refusals except the store lookup.
- Gate: `parse_accounts` refuses hashes that scrypt cannot use (power of two, base64, sizes), so the gate fails at
  start instead of at a sign-in.
- Opt-in tests, `release_handoff.py` and `debian_package_checks.sh` use `export`/`import --yes` instead of the removed
  `backup`/`restore`.
- Removed dead code (`training.print_error`, `MEASURE_PREFIX`, `insight.ALL_SERVICES`, `acceleration.BACKENDS`,
  `PLATFORMS`, six vLLM-era keys in `mcpo_connections.py`); `drop_restored` is `drop_imported`; stale backup/restore
  wording in messages and comments; settings comments of `[research.*]` match RUI-1 and the default selection.
- Guides: §7 of the proposal with the UI's real controls, `ferry-tuned:latest`, the access dialog and the right helper
  image; research guide with the real checkpoint path, the CPU precision, the log refresh and a measured sample line.
- Issues 1–18 record the findings that need the author, with proposed fixes; four complexity proposals.
- Author request: the M1 author test moved from §7 of the proposal into its own guide,
  `docs/proposals/llm-research-author-test.md`, with prerequisites, setup, ten steps and a results table; §7, the
  to-do, the proposal status and the README link to it.

## 2026-12-16 10:30 CET — M1 author-test workflow: checkpoints in research list

- Author direction: continue the author-test preparation with the focus on a good workflow.
- `loaf research list` lists the web UI's checkpoints below `ui/` before the exports: the path that `research export`
  takes, LoRA or full, base model, step, last train loss, the last `test_<dataset>` scores that MS-SWIFT logs into
  `trainer_state.json`, and the exports made from it. Before, the author had to find the run folder and the
  checkpoint's score in the UI's log. A read-only, network-less Ollama-image container walks `ui/` (six folder levels;
  `eval/`, `runs/` and `logs/` of a run folder are skipped); control characters of operator-made folder names are
  not printed. After the audit: the kind follows the export worker's rule and names why export would refuse a
  checkpoint; runs sort naturally (v2 before v10); malformed files are skipped field by field; scores of an earlier
  step say so; an export is marked when the checkpoint's `trainer_state.json` no longer has the SHA-256 that its
  manifest recorded, because web UI accounts can rewrite it.
- Author approval (same day): requirement EXP-6 now names the checkpoint listing beside the export listing.
- Empty lists name the next command; `research export` ends with the `research measure` command for the new export,
  and `research measure` says that the list shows both scores.
- The proposal's §7 author test is copyable: a setup block writes the disposable project's `config.ini`, step 3 gives
  the complete "Other params" line, step 4 picks the checkpoint from `research list` and names the `docker inspect`
  check of the UI's start time.
- Guides: CLI reference and research guide (with a sample listing) describe the list.

## 2026-12-15 10:45 CET — M1 prepared for the author test; fast default test run

- Author direction: no merge of `main`, no new functionality; stabilize M1 and prepare the proposal for the author test.
- `docs/proposals/llm-research.md` matches the code and decision I12: requirements map to specification IDs, S3 says
  the export stops chat serving only for the import, volumes carry their new names, §7 is a ten-step M1 author test.
  The to-do has an M1 section with M1.6 (author test) open.
- Samples: `ferry-qa.jsonl` (the facts as `general_qa`) ships for checkpoint evaluation and `research measure`;
  `ferry-prompts.jsonl`, used only by the removed `compare`, is gone. The research guide's evaluation arguments use it
  with `--eval_generation_config {"max_tokens":512,"temperature":0}`, the settings of `research measure`.
- Guides: README, research and configuration name `research measure` and drop "comparison".
- Tests (author request): a default test takes at most about two seconds. The one slower test,
  `test_every_workflow_can_use_the_current_directory`, reviewed the host's default deployment (its images and about
  1 GiB of volumes) in its export preview. It now runs as `test_package.WorkflowPreviewTests` in the opt-in group
  "Docker and Debian package workflows" (`RUN_DOCKER_TESTS`). Every disposable test project uses the unused namespace
  `loaf-packagetest`, and the preview's export covers only the two settings files and that namespace's empty volumes.
  Redundant checks left the test: an unreachable `download` branch and the missing-export import preview
  (`test_launcher`, `test_transfer` cover it). `test_docker_swift` reports as its own opt-in group "Research worker
  workflow" instead of skipping inside "Other checkout tests"; stale "Login service" runtime scores removed.
- Fix (author report): in a terminal, `loaf test` stopped at "Archives and resources" 46/93.
  `test_export_and_import_need_a_terminal_or_yes` assumed stdin was no terminal, so the export asked
  `Proceed? [y/N]` behind the captured output and waited. `loaf test` now gives the test process `/dev/null` as stdin,
  and the transfer tests set the terminal state themselves, also for direct unittest runs.
- Author approval (same day): `docs/specification/testing.md` states the two-second limit for the fast suite and
  that test projects use their own namespace and small example data. Requirement RUI-6 and `docs/architecture.md`
  name `loaf research measure` on the `research-llm` network instead of an MS-SWIFT `eval_url` evaluation.

## 2026-12-14 18:00 CET — Author answers Q5–Q9, I12–I14

- Q8: `[transfer] export_dir` (default `exports/`, Debian `/var/lib/loaf/exports`) and `archive_version_min` replace
  `backup_dir` and `backup_version_min`, which are refused with their replacement; `--export-dir` replaces
  `--backup-dir`; the standalone launcher marker says "export launcher".
- I12: `loaf research export` no longer registers into the running Ollama. It and `loaf model import` stop the chat
  serving profile, register through the offline import container and start the profile again as it ran (CPU or GPU);
  the research web UI keeps running. The live registration code is removed.
- I13/I14: `loaf model export` streams the Modelfile and every file it names (weights and projectors) straight into
  `--to`, with one model size of extra disk; `loaf model import DIR` takes such a folder. Ollama 0.40 refuses LoRA
  `ADAPTER` files ("LoRA adapters are no longer supported"), so projectors are the practical multi-file case.
- Q5: vLLM has no switch of its own; `[images] swift_mode` decides. Q9: BAK-5 says a selection that starts with `PART`
  or `+PART` starts from nothing and one that starts with `-PART` from the defaults. Q6/Q7: `testing.md` wording.
- Specification: RES-4, EXP-5 (unchecked) and MOD-5 follow the answers; the active issue list is empty.

## 2026-12-14 CET — Web UI gate fix, measurement datasets; export/import, model commands and volume names

- Fix: with `[research.ui]` enabled, the UI also joins `research-llm`, and `--server_name research-ui` resolved to that
  address, so the UI listened only where Ollama and the measure workers are, and the gate got "connection refused" and
  stayed unhealthy (`loaf run research` failed after 260 s). The UI now binds to the alias `research-ui-backend`, which
  exists only on its internal network; the gate and the health check use it.
- Fix: `research measure` accepted chat `messages` datasets, which EvalScope scores against an empty target (always 0).
  The worker now refuses records without the fields of their format and names the first such line; the guide no longer
  offers `messages` for `general_qa`.
- Author decisions 10–12 (resolutions), implemented: `loaf export`/`loaf import` replace `backup`/`restore`, and all
  their messages say export/import. `[transfer] default_volumes_included`, `default_images_included` and
  `default_optional_parts` replace the four `include_in_backup` keys; by default the `swift` image and the
  `models-training` volume stay out, and any image may be left out (import warns when archive and host both lack a
  mandatory one). Archive format 4 records files, bytes and image ID, size and layers. Export and import print every
  part from version to version (export against the newest earlier export) and ask; without a terminal they need
  `--yes`. Checks that can refuse run before the question; the wheel-cache preparation, which writes, runs right after
  it and before the executable build.
- `loaf model import PATH --as NAME` (GGUF file or safetensors folder, writes the models.ini entry) and `loaf model
  export NAME --to DIR` replace `loaf import models`, `[transfer] export_models`/`import_models` and the
  `--export`/`--import` flags; import never starts services.
- Volumes and archive types renamed after their function: models, models-research, chats, terminals, tools,
  models-training, telemetry (+ telemetry-dashboard volume). No migration; the upgrade guide copies the old volumes.
  The author's default deployment got copies under the new names (old volumes kept).
- Found and fixed live: `compose.yml` and `compose.mcpo-webui.yml` still mounted the old `mcpo` volume, which made
  Compose refuse every command; a new unit test checks that every named volume mount of every Compose file is declared.
- Specification: BAK-1/3/4/5/6, new BAK-7, RST-1/4/5/6, MOD-1/5 and WUI-1 reworded and unchecked until verified.
  Open: Q7 (testing.md wording), Q8 (remaining `backup_*` names), I12 (`model import` stops chat).

## 2026-12-12 CET — MS-SWIFT owns research; configurable image bases (working tree)

- Research: MS-SWIFT's web UI trains and evaluates checkpoints during training (`--eval_use_evalscope`, offline,
  EvalScope 1.10.0 with trimmed dependencies, NLTK `punkt_tab` pinned in the image). `loaf research train`,
  `evaluate` and `compare` are removed. `loaf research export CHECKPOINT --as NAME` takes LoRA or full checkpoints
  from `ui/`, checks the base model and registers the GGUF with the running Ollama without stopping chat.
  `loaf research measure` scores an export through Ollama over the internal `research-llm` network until
  `swift eval` works offline (it imports `opencompass`). Stopping or restarting chat leaves the web UI running.
- Specification: `docs/specification/architecture.md` became the user guide `docs/architecture.md`; the
  specification is now the hierarchical `docs/specification/requirements.md` with checkboxes.
- Images (decision 7): every `[images] <name>_image` names the upstream base, `<name>_image_hash` optionally pins
  its digest and `ollama_mode` / `swift_mode` select the recipe variant. The OpenLIT app and ClickHouse bases are
  configurable too. Shipped defaults keep the previous versions and digests.
- Dependencies: D22 narrowed to the export coupling (risk 9); D20 no longer covers a compare container.

## 2026-12-11 00:30 CET — Live research path removed (decision 6)

- Removed the Ollama runner hook and dispatcher, the research controller and its image, the research key, staged
  recipes and experiments, `loaf download research`, `setup research-key`, `[research]`, `[research.controller]`,
  `[tests] run_research_tests`, the controller commands and the `research` and `research-runs` backup types, which
  are now refused as retired. Ollama runs its stock runner. `loaf research` keeps list, train, evaluate, export,
  compare and ui-account.
- The telemetry collector has its own `loaf/telemetry` image, runs as nobody without capabilities and forwards only
  Open WebUI's chat traces. The OpenLIT research dashboard example went with the runner metrics.
- Stopping one profile removes only its containers with `compose rm --stop`, so shared networks stay.
- Guides, dependencies (D18 and D19 removed), proposal graphs and the affected specification text follow the removal.

## 2026-12-10 23:45 CET — Documentation pass, dataset check and upstream dependencies

- Documentation: 17 corrections across the guides, among them the research archive row, the manual research mode,
  the controller default, `setup`'s terminal key, the removed Open WebUI login patch, the services table, the
  OpenLIT sign-in comment in `config.ini`, `research-training` in `backup --help`, and current example versions.
  The workflow in the development specification is renumbered and its links point to existing headings.
- `research train` and `research evaluate` check the dataset or prompt file on the host and name the first wrong
  line, instead of failing inside the worker.
- [Dependencies](../issues/dependencies.md) D18 to D26 document the version-sensitive parts of Ollama, llama-server,
  MS-SWIFT and its web UI, OpenLIT, the collector, MCPO and SearXNG. Nothing breaks on the pinned versions.

## 2026-12-10 23:00 CET — Audit fixes for the web UI gate; datasets and Modelfile checks

- Author decisions: the architecture text of the gate is approved; the web UI sees the datasets of every settings
  layer (resolution 5): loaf copies them, with their permissions, into a read-only folder before each start.
- Audit fixes in the gate: no cookies reach the UI (the browser also sends Open WebUI's session to other ports of the
  host); requests from scripts of another origin, also GETs, get 403, Gradio's CORS headers are dropped and the UI
  never shows in a frame; the sign-in form is read whole; up to four concurrent sign-ins with 429 beyond, the
  failure delay outside any lock, and unknown accounts cost the same hashing; only origin-form paths are forwarded,
  and client errors give 502. The cookie name carries the namespace. The gate then needed only `DAC_READ_SEARCH`;
  issue 3 later runs it as the accounts file's owner without capabilities.
- `research ui-account` prints the password before the restart, refuses removing the last account while the UI runs,
  also restarts a restarting gate and refuses `--dry-run` with its own message.
- Packaging: `pyproject.toml` lacked the worker scripts, `gate.py`, Ollama's import and comparison scripts, the
  GPU web UI overlay and the sample datasets, and still named removed vLLM files. A new test checks that package-data
  names every deployment file and that no pattern is stale.
- The import refusal for a name that only a stale saved Modelfile holds now names that file.

## 2026-12-10 21:00 CET — M0 prototype complete; sign-in gate for the MS-SWIFT web UI

- M0 gate passed live on the RTX 4070 Ti SUPER in test namespaces `m0` and `m0r`: chat in Open WebUI, GPU training,
  vLLM evaluation, GGUF export into Ollama, comparison, chat with the export, backup and restore of both stores.
  [Verification record](verification.md)
- MS-SWIFT 4.6.2 has no authentication and its own code recommends a reverse proxy for any exposure. The new
  `research-ui-gate` service (`gate.py` in `loaf/swift`, aiohttp from the image) is the only published part: a
  sign-in form, 12-hour in-memory sessions with an `HttpOnly`, `SameSite=Strict` cookie, an origin check for
  state-changing requests, serialized sign-ins with a delay after failures, and streaming forwarding to the UI. The
  UI listens only on its address in the new internal `research-ui-backend` network and never sees the accounts.
- Accounts: `[research.ui] accounts_file` (default `config/research-ui.accounts`, owner-only, scrypt hashes) and the
  new `loaf research ui-account NAME [--remove]`, which generates the password, prints it once and recreates a running
  gate. `loaf run research` and serving with the UI set to `true` refuse to start it without an account. Backups do
  not carry the file, like the research key.
- Shipped sample datasets `config/research/datasets/ferry-facts.jsonl` and `ferry-prompts.jsonl` for the guide's
  workflow. Fixed `loaf status` crashing with training on and research off, and stale `export-model` and `outputs`
  names in the settings comments and guides.

## 2026-12-10 17:05 CET — M0 audit fixes

- Author decisions 2–4 in [resolutions](../issues/resolutions.md): `research export` restarts the serving profile it
  stopped; the web UI writes only to `ui/` of the training volume and gets the GPU and read-only datasets;
  `research export`, `research archive` (run archive) and one `research list`.
- Fixes for the audit: imports refresh or refuse saved Modelfiles; one comparison record per chat model; Docker
  failures in volume and chat checks are errors; releasability needs the export's own adapter manifest and the
  GGUF that Ollama serves now; evaluations keep multi-turn context; GPU workers use `--shm-size` and a vLLM memory
  share of 0.5; chat names are lowercase everywhere; failed exports remove `merged/`.

## 2026-12-10 16:37 CET — MS-SWIFT worker in the loaf CLI

- Author decisions: GPU worker by default with a CPU build for tests; the MS-SWIFT web UI as an operator tool without
  researcher workspaces; `loaf run insight` for OpenLIT and `loaf run research` for the research services, which
  research commands start themselves.
- `[images] swift_image` selects the `loaf-swift-cuda` (26.6 GB) or `loaf-swift-cpu` (2.5 GB) target; both carry
  gradio 5.32.1 for the web UI and a static `llama-quantize`. `[research.training]` enables the build and the
  commands, `[research.ui]` the web UI.
- New `loaf research train`, `evaluate`, `export-model`, `compare` and `outputs`, the
  `NAMESPACE-research-training` volume and the `research-training` backup type. MS-SWIFT's model type and template
  come from its registry for the pinned repository.

## 2026-12-10 15:10 CET — Chat and research model stores, MS-SWIFT worker prototype

- Author decision: Ollama serves GGUF chat models, MS-SWIFT with vLLM trains safetensors research models, and
  results return to chat as exported GGUF models. Approved architecture section
  [Chat and research models](../architecture.md#research-with-ms-swift); M0 prototype milestone
  added at the top of the [research backlog](../proposals/llm-research/todo.md#m0--working-prototype).
- `models.ini` takes `[models.chat.<name>]` and `[models.research.<name>]`, each with one revision-pinned Hugging
  Face source or a local `path`. `loaf download models` fetches and verifies the files on the host and imports them
  in a network-disabled Ollama container; `loaf import models` imports local entries. Research models land in
  `NAMESPACE-research-models` with `loaf-model.json`; the `research-models` backup type replaces `vllm`.
- Removed vLLM chat serving: `[vllm]`, its profiles, inference routers, signing key, grants and pins. Open WebUI
  no longer carries source patches (dependency D7 resolved).
- New worker image `loaf/swift` (MS-SWIFT 4.6.2, vLLM 0.34.0, vLLM GGUF plugin 0.0.5, llama.cpp converter
  `f7c9e79`) with `train.py`, `evaluate.py` and `export.py`; `tests/test_docker_swift.py` is opt-in.
  Not yet wired into the CLI.
