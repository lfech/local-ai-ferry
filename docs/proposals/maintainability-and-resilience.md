# Maintainability and resilience: lifting the low scores of the v0.18.0 review

[Project overview](../../README.md) · [ToDo](../specification/todo.md#v0190) ·
[Verification guide](../specification/testing.md) · [Quality and assurance backlog](../records/quality-assurance.md) ·
[Export and import](../loaf/transfer.md) · [Upgrade](../loaf/upgrade.md)

2027-01-02 · **Senior system engineer proposal for v0.19.0, for the author's review.** Every decision below is marked
as the senior system engineer's (SE decision) or as the author's to take. Nothing here changes the specification; the
parts that would are listed under [Questions for the author](#questions-for-the-author).

## The author's order

> Let the system engineer think of ways to improve the maintainability, failure resiliency and similar topics of this
> repo, that previously scored low.

The outside review of v0.18.0 (2027-01-02, reading only) scored lowest: ease of taking over the code 5.5, release
reliability 5, upgrades 5, getting started 5, inference flexibility 5.5, training 6 and ease of operation 7. The outside
review's items of [todo v0.19.0](../specification/todo.md#v0190) already take its findings. This proposal adds what
makes those scores rise for good: it refines items 2, 11, 29 and 35 instead of repeating them, and leaves getting
started and the quick start to the documentation work of the same cycle.

## Answer in short

The December faults share one cause: **the tests proved the configuration the developer built, not the one a user
gets.** The default `cuda-slim` training worker is not among the test images, the shared Debian deployment was only
tested with one user and a mocked `os.open`, and the downloaded-model path was not in the matrix of the export and
promotion workers. A release also went out on a test record that had been edited by hand after partial reruns. The
fix is a release gate bound to the released tree, with checks that the shipped defaults are what the tests run.

Taking over the code is hard less because of two long files than because of **hidden contracts**: 166 test patches of
module globals, Luntu's guard calling CLI command functions with a hand-built `argparse` stand-in, and no map of
which module keeps which invariant. The split of `cli.py` and `transfer.py` (item 29) is safe only with a guard that
fails when a patch stops reaching its target, and a move-only check that proves the bodies did not change.

Upgrades hurt because every archive format change ends the readability of older exports, and the next plain format
number (8) already collides with the encrypted one. A format registry, a schema snapshot that makes every change
explicit, golden archives and a rehearsal from the real previous release make changes rare, visible and tested.
Whether a release should also read the previous format is the author's choice: it conflicts with GEN-4.

Operation lacks three checks: free space before a transfer, an unhealthy service failing `loaf status`, and a model
check on demand. Log limits (item 11) get their values here.

## What was found (verified, read-only)

| Finding | Evidence |
| --- | --- |
| `cli.py` has 5,264 lines and 212 functions, `transfer.py` 4,501 and 208; no function is longer than 121 lines | AST count; longest: `export_command` 121, `backup` 120, `add_options` 115, `validate_manifest` 98 |
| Tests patch 104 names of `cli` and 62 of `transfer` where they are defined, and 5 that `cli` only imports (`getpass`, `project_lock`, `replace`) | AST scan of `python-package/tests/*.py` for `patch.object(cli\|transfer, "NAME")` |
| A patch that misses its target already ran a real restore in the default namespace | [development record](../records/development.md) 2026-12-29 03:10: `GuardBackupTests` stopped the services of a running deployment |
| No tripwire keeps Docker out of the baseline or tests out of the default namespace | no namespace or `docker` guard in `src/loaf/testing.py` or `tests/__init__.py` |
| Luntu's guard calls `cli.start_command`, `stop_command`, `build_command`, `start_luntu`, `execute_plan` with `commands._args`, a `SimpleNamespace` of 11 fields; `cli.py` reads 59 different `args.` attributes | `commands.py:1696`, `commands.py:369-749`; today the five functions read no field that `_args` lacks |
| The default training worker is `cuda-slim`; the test images build only `cpu` and `cuda` | `config.py:565` (`swift_mode` default), `tests/test_docker_swift.py:160-161` |
| The v0.15/v0.16 lock fault is covered by a test that mocks `os.open`, not by two real users | `tests/test_locks.py:37-54`; `debian_package_checks.sh` creates no second user |
| The Debian upgrade check starts from a repack of the built package with a lower version, not from the released previous package | `tests/test_debian.py:29`, `debian_package_checks.sh:162` |
| The v0.18.0 badge run failed; the table and the Docker badge were "updated by hand" after reruns of the touched tests | [test record](../records/testing.md) 2027-01-02 02:10:55; AGENTS.md says only `loaf test --badges` writes it |
| `loaf test` records no commit or tree; `scripts/release.py` checks the version and the tag only | `testing.py` (no `rev-parse`), `scripts/release.py:39-101` |
| Archive formats 2, 3, 4, 5 and 7 in five weeks; each release reads only its own (`ARCHIVE_VERSION_MIN = ARCHIVE_VERSION = 7`) | `config.py:32-35` at commits `500d41e`, `b8fb77c`, `d213338`, `a93c7a7`, `84ec91c` |
| Encryption is a version number (8): the next plain format 8 would be read as encrypted | `config.py:35`, `transfer.py:814-824` |
| No archive of an earlier format is kept as a test fixture | `tests/fixtures/` holds `defaults` and `luntu_schema_fields.json` only |
| The settings database has no schema version; columns are added by probing | `store.py:140-152`, no `user_version` |
| No free-space check before export or import; `loaf status` does not report free space | only `system.py:187` (Luntu's sidebar) calls `disk_usage` |
| `loaf status` judges health only for the insight services; an unhealthy Open WebUI still passes preflight | `readiness.py:476-486`, `cli.py:2635-2665` |
| The mypy run checks `src/loaf/*.py`: modules of a subpackage would fall out of it | `pyproject.toml` `[tool.mypy] files` |

Assumed, not verified: that the baseline makes no Docker call today (the tripwire of M-2 shows it); that an older
launcher carried in an export reads and writes a newer settings database without harm (M-19 tests it).

## Work packages

Order: the guards (M-1, M-2, M-6) come first, because they make the split safe. The split of `transfer.py` (M-3) then
`cli.py` (M-4, M-5) follows in short move-only steps; the behaviour items 32, 33 and 34 of the todo start on a file only
after its step landed. The release gates (M-9 to M-13), the archive work (M-14, M-15, M-17, M-19) and operation
(M-20, M-21, M-23) run in parallel to the split, since they touch other files. "Target" says where the package goes:
the v0.19.0 todo, an issue for an author decision, or later.

| Id | Work package | Size | Lifts | Decided by | Target |
| --- | --- | :-: | --- | --- | --- |
| M-1 | Patch where defined: a test that fails when a patch misses its target | S | take-over, release | SE | todo v0.19.0 |
| M-2 | Tripwires: no Docker in the baseline, never the default namespace | S | release, take-over | SE (VER-3, passive rules) | todo v0.19.0 |
| M-3 | Split `transfer.py` into the package `loaf.transfer` (refines item 29) | L | take-over | SE | todo v0.19.0 |
| M-4 | Split `cli.py` into the package `loaf.cli` (refines item 29) | L | take-over | SE | todo v0.19.0 |
| M-5 | Typed operations for Luntu's guard instead of `commands._args` | M | take-over, release | SE | todo v0.19.0 |
| M-6 | Size, complexity and typing budgets that only shrink | S | take-over | SE | todo v0.19.0 |
| M-7 | Code map: modules, invariants, guarding tests, where decisions live | M | take-over | SE | todo v0.19.0 |
| M-8 | Critical-path register and review freshness (refines item 35) | M | take-over | SE; the review is the author's | todo v0.19.0 |
| M-9 | Release evidence bound to the released tree | M | release | author (testing.md, releases.md) | issue: author decision |
| M-10 | The shipped defaults are the tested ones (`cuda-slim`) | S | release, training | author (test-images decision 1) | issue: author decision |
| M-11 | Every fix names its regression test (with item 2) | S | release | SE; wording in development.md: author | todo v0.19.0 |
| M-12 | Model origins × workers matrix | S | release, training | SE | todo v0.19.0 |
| M-13 | Shared system deployment with two real users | M | release | SE | todo v0.19.0 |
| M-14 | Archive format: encryption as a field, one registry, a schema snapshot | M | upgrades | SE | todo v0.19.0 |
| M-15 | Golden archives of every format a release names | M | upgrades, release | SE | todo v0.19.0 |
| M-16 | Read the previous archive format before v1.0 | S | upgrades | author (GEN-4) | issue: author decision |
| M-17 | Upgrade rehearsal from the real previous release | L | upgrades, release | SE | todo v0.19.0 |
| M-18 | Safety export before a one-way upstream migration | M | upgrades, data safety | author (new behaviour) | issue: author decision |
| M-19 | Schema version of the settings database | S | upgrades | SE | todo v0.19.0 |
| M-20 | Free space before a transfer, and in `loaf status` | M | operation | SE (validate before mutate) | todo v0.19.0 |
| M-21 | `loaf status` fails on an unhealthy or restarting service | S | operation | SE (STS-1 names services) | todo v0.19.0 |
| M-22 | Model check on demand (`loaf models verify`) | M | operation, data safety | author (new CLI surface) | issue: author decision |
| M-23 | Log limits: values and the check (refines item 11) | S | operation | SE | todo v0.19.0 |
| M-24 | An inference seam beside Ollama | L | inference | author (architecture) | later |

Spawn budget for the todo packages: one developer per package, *backend* for M-1 to M-8, M-11, M-12, M-14, M-15,
M-19 to M-21 and M-23, *infrastructure* for M-13 and M-17; M-3 and M-4 each one developer at a time (they own the
whole file while they move it); one writer for M-7 and M-8; verification and an auditor at the gate. Test namespaces
of M-13, M-15 and M-17 are their own; none needs the GPU.

## Taking over the code

### M-1 Patch where defined

- **Goal:** a test patch either reaches the code it means or fails. After a split, `patch.object(cli, "start_command")`
  no longer intercepts a call that `loaf.cli.operations` makes to its own `start_command`, and the test then runs the
  real function, as `GuardBackupTests` once did.
- **Decision (SE):** a test in `test_testgroups.py` (or a new `test_patches.py`, registered in `testgroups.py`) walks
  the AST of every test module and refuses `patch.object(MODULE, "NAME")` and `patch("loaf.MODULE.NAME")` unless NAME
  is defined at the top level of MODULE's own source, not imported into it. The 5 imported-name patches of today move
  to their defining module (`locks.project_lock`, `getpass.getpass`, `dataclasses.replace` through a local wrapper).
  Rejected: re-exporting moved names from a façade (the patch then changes the façade, not the caller); `autospec`
  everywhere (catches signatures, not the target).
- **Files:** the new test, the five patches in `tests/`.
- **Acceptance test, first:** the checker reports the 5 known patches on today's tree, and a synthetic module that
  patches an imported name.
- **Size and risk:** S; none at run time.
- **Order:** first of all, before M-3.

### M-2 Tripwires in the test runner

- **Goal:** a missing mock can no longer touch a real deployment. VER-3 says the baseline needs no Docker; the passive
  rules forbid the default namespace.
- **Decision (SE):** while the baseline and `extended` parts run, `loaf test` puts a `docker` shim first on `PATH`
  that exits 97 and names the test, and replaces `subprocess` calls of `docker` through one wrapper that raises; a
  baseline test that reaches Docker fails. For the Docker parts the same wrapper refuses any command whose Compose
  project, volume or container prefix is the default namespace `loaf`.
- **Files:** `src/loaf/testing.py`, `tests/__init__.py` (the wrapper), `tests/test_testing_runner.py`.
- **Acceptance test, first:** a baseline test that calls `docker ps` fails with the test's name; a Docker-part test
  that runs `docker volume ls` with `--filter label=com.docker.compose.project=loaf` is refused.
- **Size and risk:** S; tests that call Docker without saying so surface at once and must be moved to their part.
- **Order:** with M-1.

### M-3 Split `transfer.py` (refines item 29)

- **Goal:** the archive trust boundary, the volume commit path and the format contract each sit in a file that one
  person can review in a sitting, and that item 35's human review can name.
- **Decision (SE), target modules** (sizes from the current functions):

  | Module | Holds | Lines |
  | --- | --- | ---: |
  | `loaf/transfer/__init__.py` | `TransferError`, the public names that `cli`, `backups`, `guard`, `commands`, `luntu` use | ~150 |
  | `transfer/manifest.py` | format constants and type tables, `validate_manifest`, `read_manifest`, `read_head` (the format contract of M-14) | ~400 |
  | `transfer/archive.py` | `Archive`, `open_archive`, streams, hashing reader and writer, keys, `check_member`, `unpack`, `write_archive` (the trust boundary) | ~650 |
  | `transfer/files.py` | project files, checkout, installers, staging and publishing | ~720 |
  | `transfer/volumes.py` | helper scripts, stash, rollback, commit, the import note, `recover_import` (the data-loss path) | ~700 |
  | `transfer/payloads.py` | volume payload, MCPO, Modelfile and model-layer checks (item 32 lands here) | ~500 |
  | `transfer/settings.py` | settings and secrets members | ~120 |
  | `transfer/export.py` | `backup` and its stages, review tables, `verify_backup` | ~750 |
  | `transfer/restore.py` | `import_targets`, `restore` and its stages | ~450 |

- **Move-only rule (SE):** each step moves functions verbatim and changes imports only. `scripts/check-move.py OLD
  NEW...` compares `ast.dump` of every top-level function and class of the old file with its single new copy and
  lists every difference; the pull request lists the accepted ones (qualified names only). Steps: (a) `manifest` and
  `archive`; (b) `files`, `volumes`, `payloads`, `settings`; (c) `export`, `restore`, and the package's
  `__init__`. Tests move their patches to the defining module in the same step (M-1 enforces it).
- **Also in each step:** `pyproject.toml` `[tool.mypy] files` gains `src/loaf/transfer/*.py`; the power-loss check's
  named on-disk states stay byte-identical (they watch file names, not modules).
- **Files:** `src/loaf/transfer.py` → `src/loaf/transfer/`, the tests that patch it, `pyproject.toml`,
  `scripts/check-move.py`.
- **Acceptance test, first:** `check-move.py` on the unchanged tree reports nothing; after each step: baseline and
  `extended` with the same test count, the Docker part's archive groups, `loaf test power-loss` (small), M-1 green,
  mypy and Ruff clean, a wheel and the standalone executable build and import an export of the step before.
- **Size and risk:** L (three steps of about a day each). Risks: a patch left on the façade (M-1), a circular import
  (`manifest` depends on nothing in the package; `restore` and `export` depend on the rest, never the reverse), the
  code signature of the standalone (it covers the new files because it hashes the tree).
- **Order:** after M-1 and M-2; before todo items 32, 33 and 34 touch these functions.

### M-4 Split `cli.py` (refines item 29)

- **Decision (SE), target modules:**

  | Module | Holds | Lines |
  | --- | --- | ---: |
  | `loaf/cli/__init__.py` | `main`, `run_command`, dispatch, `resolve_project`, `load_deployment` (`loaf.cli:main` stays the entry point of `pyproject.toml`, `build-deb.sh`, `release-launcher.sh`) | ~500 |
  | `cli/parser.py` | `CommandHelp`, `ArgumentParser`, `add_options`, `parse_*`, `check_*_options` (no Docker, no files) | ~1,280 |
  | `cli/compose.py` | `Compose`, `execute_plan`, `plan`, `docker_query`, notes, `follow_logs` | ~650 |
  | `cli/operations.py` | `start_command`, `stop_command`, `build_command`, `start_luntu`, `apply_settings`, worker and service plans (what the guard calls; M-5) | ~490 |
  | `cli/setup_commands.py` | setup, package, clean, resources, `run_tests` | ~800 |
  | `cli/settings_commands.py` | status, secrets, config, pins | ~470 |
  | `cli/transfer_commands.py` | export, import, models, archive unlocking | ~810 |
  | `cli/research_commands.py` | research and training commands | ~270 |

- **Move-only rule, steps:** as in M-3: (a) `parser` and `compose`; (b) `operations` (then M-5); (c) the command
  modules. `completion.py` reads `cli.COMMAND_HELP`, `cli.add_options` and the part tables: they stay reachable as
  `loaf.cli.NAME` through `__init__`, which is fine for reading (M-1 is about patching).
- **Files:** `src/loaf/cli.py` → `src/loaf/cli/`, `commands.py`, `completion.py`, tests that patch `cli`,
  `pyproject.toml` (mypy files).
- **Acceptance test, first:** as in M-3, plus `loaf --help` and every `loaf COMMAND --help` unchanged
  (`test_documentation.test_command_reference_covers_every_command_and_global_flag`), and the Debian package's
  checks on Debian 12 and 13.
- **Size and risk:** L; the same risks as M-3; `parser.py` stays the largest module and is the least risky (pure).
- **Order:** after M-3; item 33 (export encryption) and item 34 (restore warning) touch `transfer_commands.py` after
  step (c).

### M-5 Typed operations for the guard

- **Goal:** the guard and the CLI call one typed interface. Today `commands._args` must carry every `args.` field that
  the called CLI functions, and the functions they call, read; a new option read in `start_command` breaks only
  Luntu, at run time, in the guard: the class of fault that passes the CLI tests.
- **Decision (SE):** `cli/operations.py` takes a frozen dataclass `RunOptions` (dry run, verbosity, CPU, mode, attach,
  no cache, apt repositories, save only, research, yes, name) instead of `args`; `cli` builds it from the parsed
  arguments, `commands.py` builds it directly, and `_args` goes. mypy then checks both callers. Rejected: a test that
  compares `_args` with the fields read (keeps the hidden contract); passing keyword arguments one by one (ten
  parameters per call).
- **Files:** `cli/operations.py`, `cli/__init__.py`, `commands.py`, `tests/test_commands.py`,
  `tests/test_host_commands.py`.
- **Acceptance test, first:** a test that the operations' signatures take no `argparse.Namespace` or
  `SimpleNamespace`; the guard's start, stop, restart, build and apply-settings paths pass with mocked Compose.
- **Size and risk:** M; behaviour changes are possible here, so it is not move-only: review it as a change.
- **Order:** after M-4 step (b).

### M-6 Budgets that only shrink

- **Decision (SE):** a test lists every module of `src/loaf` (outside `data/`) over 1,500 lines and every function over
  100 lines, against a checked-in allowance; a new excess fails, a shrinking one must lower the allowance. Ruff adds
  `C90` with `max-complexity = 15` and the current excesses as per-file ignores. New modules of M-3 and M-4 enter a
  second mypy block with `disallow_untyped_defs` and `check_untyped_defs`. Rejected: hard limits at once (blocks the
  cycle), no limits (the two files grew to their size one function at a time).
- **Files:** `pyproject.toml`, a new test, `tests/fixtures/budgets.json`.
- **Acceptance test, first:** the test passes on today's tree with today's allowance and fails on a synthetic 101-line
  function.
- **Size and risk:** S; none.

### M-7 Code map

- **Goal:** a successor finds, for any module, what it does, which requirement ids it serves, which invariants it keeps,
  and which tests guard them, without reading the code first.
- **Decision (SE):** `docs/loaf/code-map.md` (placed where the documentation layout of this cycle puts developer pages):
  one table per area (CLI and deployment, Luntu, images and packaging, training), one row per module: purpose,
  requirement ids, invariants in one line each (for example "`volumes`: a replaced volume's data stays in the stash
  until the import note is gone"), guarding test classes. A closing section says where decisions live: the
  specification, the proposals' *Author decisions* sections, the development record's "system engineer decision"
  lines. `test_documentation` fails when a module of `src/loaf` or of Luntu's backend is missing from the map.
- **Files:** `docs/loaf/code-map.md`, `README.md` (guide table), `tests/test_documentation.py`.
- **Acceptance test, first:** the documentation test lists the modules missing from an empty map.
- **Size and risk:** M; it ages unless the test holds it; the test checks presence, not truth, so M-8 carries the
  critical parts.
- **Order:** after M-4, so that it maps the final modules.

### M-8 Critical-path register and review freshness (refines item 35)

- **Goal:** make "reviewed by a person" a fact that a reader can check per file, and keep it true after changes.
- **Decision (SE):** `docs/records/review.md` lists the critical paths: the Docker socket proxies (`dockerproxy.py`,
  `proxypolicies.py`), the command guard (`guard.py`, `commands.py`), the archive trust boundary
  (`transfer/archive.py`, `transfer/manifest.py`, `transfer/payloads.py`), the commit and recovery path
  (`transfer/volumes.py`, `transfer/restore.py`), the locks (`locks.py`), secrets (`store.py`, `vault.py`,
  `exportcrypt.py`) and Luntu's gate (`gate.py`). Each row: the invariants it keeps, the failure-mode rows of
  [What a failure leaves](../loaf/transfer.md#what-a-failure-leaves) and of the power-loss states (QA P0-02), the
  reviewer, the date and the SHA-256 of the reviewed file. A documentation test prints which registered files changed
  since their review; the release notes state the share reviewed. It warns, it does not fail: failing would make every
  fix wait for the author.
- **Files:** `docs/records/review.md`, `tests/test_documentation.py`.
- **Acceptance test, first:** the test reports a registered file whose hash differs from its row.
- **Size and risk:** M for the register; the review itself is the author's (item 35) and is not sized here.
- **Order:** after M-3, so that the rows name the final files.

## Release reliability

What each December fault needed, and the gate that now catches its class:

| Release | Fault | Why the tests passed | Gate |
| --- | --- | --- | --- |
| v0.15.0, v0.16.0 | Luntu's changes failed in the shared Debian deployment: another user's lock file could not be opened with `O_CREAT` (`fs.protected_regular=2`) | one user; the regression test mocks `os.open` | M-13 |
| v0.16.0 (to v0.16.1) | fine-tuning failed offline: the default `cuda-slim` worker loaded a Hub kernel | the test images build `cpu` and `cuda`, not the default | M-10, M-9 |
| v0.17.0 | export and promotion refused a base model under `/models/hub` | no test combined a downloaded model with those workers | M-12, M-11 |
| v0.18.0 | released on a failed badge run, edited by hand after partial reruns | no rule binds the evidence to the released tree | M-9 |

### M-9 Release evidence bound to the released tree

- **Goal:** a release can only be tagged when a complete, unedited run of the required parts passed on exactly the
  tree that is tagged; item 26 then adds the installed artifacts to the same evidence.
- **Proposal (needs the author):** `loaf test --badges` writes `data/tests/evidence.json`: commit, whether the tree was
  clean, the hash of the tracked files, the parts and profiles, counts, the names of failed and skipped tests, and the
  digests of the artifacts that item 26 installs. `scripts/release.py` refuses to tag unless an evidence file matches
  HEAD's tree, covers the required parts (proposed: `baseline`, `extended`, `docker`, `network`, `cpu`, `gpu`,
  `browser --full`, `power-loss --full`) with no failure and no skip in them. A rerun after a failure is allowed: it
  writes its own evidence for the same tree, and the union must cover every failed test; a change of the tree needs a
  new complete run of the parts its files belong to (the groups of `testgroups.py` tell which). The test record is then
  generated from the evidence, never by hand.
- **Files:** `src/loaf/testing.py`, `src/loaf/badges.py`, `scripts/release.py`, `tests/test_release.py`,
  `tests/test_testing_runner.py`; after approval `docs/specification/testing.md` (*Check a release candidate*) and
  `docs/loaf/releases.md` (*Quick release*).
- **Acceptance test, first:** `release.py --dry-run` refuses with no evidence, with evidence of another tree, with a
  skip in a required part, and accepts the union of a failed run and a passing rerun of its failures on the same tree.
- **Size and risk:** M. Risk: a release takes a full run after each late fix; the rerun rule keeps that bounded.

### M-10 The shipped defaults are the tested ones

- **Goal:** every default that a user gets without choosing (the `cuda-slim` worker, the default images, the default
  export selection, the default Open WebUI image) has a non-skipped test in a required part.
- **Proposal:** a test reads the defaults of `config.py` for image modes and variants and fails when a default has no
  declared test image; today it names `swift_mode = cuda-slim`. The offline training test of `test_docker_swift.py`
  then runs on the `cuda-slim` test image under the GPU lock. This needs the author: the test-images decision 1 keeps
  the `cpu` and `cuda` workers between runs. Until then, the check lists `cuda-slim` as a known gap that M-9 prints in
  the evidence.
- **Files:** `tests/test_docker_swift.py` (`SWIFT_WORKERS`), a new check in `tests/test_testgroups.py`.
- **Acceptance test, first:** the check fails on today's tree naming `cuda-slim`.
- **Size and risk:** S for the check, M for the image (disk and build time, about as large as `cuda`).

### M-11 Every fix names its regression test

- **Decision (SE) for the mechanism:** from v0.19.0 on, every "Fixed" line of a development record entry names its
  regression test (`module.Class.test_name`), which the record already does in places ("Regression test in the
  baseline: ..."). `test_documentation` checks that each named test exists. The test must fail on the faulty code
  (QA P1-07); the developer shows it in the hand-back. Item 2's missing `research_model_folder` test is the first.
  The rule's wording in `development.md` needs the author.
- **Files:** `tests/test_documentation.py`; after approval `docs/specification/development.md`.
- **Acceptance test, first:** a record entry with an unknown test name fails the documentation test.
- **Size and risk:** S; none.

### M-12 Model origins × workers

- **Decision (SE):** one parametrized test drives the path and record resolution of every worker (train, evaluate,
  export, promote, register, measure) with fixture folders of every model origin: a built model
  (`/models/NAME`, `loaf-model.json`), a download (`/models/hub/NAME`, `loaf-download.json`), a research model, and a
  checkpoint of each. A new origin or worker must be added to the table, or the test names the missing pair.
- **Files:** `tests/test_swift_export.py` or a new `tests/test_model_origins.py`; `data/docker/swift/swift_common.py`
  only if a worker does not yet use its shared functions.
- **Acceptance test, first:** the matrix with `evaluate.research_model_folder` and `/models/hub/NAME` (item 2).
- **Size and risk:** S; none.

### M-13 Shared system deployment with two real users

- **Decision (SE):** the power-loss virtual machine (it has Docker and a kernel of its own) gets a second task: install
  the built Debian package, set `fs.protected_regular=2`, create two users of the `docker` group, let the first run
  `loaf --system run` and the second a locked command (`loaf --system restart`) and the guard's *Save and apply*
  path, then the reverse. A container is not enough: it shares the host's sysctl.
- **Files:** `tests/power_loss/guest.py`, `tests/power_loss/init.sh`, a new test class in `tests/test_debian.py`.
- **Acceptance test, first:** with `locks.lock_file` of v0.16.0 (`O_CREAT` on another user's file) the task fails;
  with today's it passes.
- **Size and risk:** M; it lengthens the power-loss part by about one minute (assumed).

## Upgrades

### M-14 Archive format: encryption as a field, one registry, a schema snapshot

- **Decision (SE):**
  1. **Encryption is a field, not a format.** From the next format change on, a plain and an encrypted export share
     one format number (9 or higher), and `encryption` in `loaf.json` says whether members are encrypted; format 8
     stays readable as "format 7, encrypted" for as long as format 7 is. An older loaf still refuses the new exports,
     because it does not know the number. This removes the collision of a plain format 8 with the encrypted one.
  2. **One registry.** `transfer/manifest.py` holds a table of formats: number, the release that introduced it, what
     changed, and whether this release reads it. Import's refusal message and
     [Archive contents](../loaf/transfer.md#archive-contents) come from it.
  3. **A schema snapshot.** `tests/fixtures/archive-schema.json` records the manifest keys, the member names, the
     type table and the member layout that the export writes. A test compares what an export of a fixture deployment
     writes with the snapshot; a change fails until the format number is raised and the snapshot and the registry
     are updated in the same change. Accidental changes are caught; intended ones become explicit.
  4. **At most one format change per release.** v0.19.0's source manifest (Core functionality 3) and any change of
     items 32 or 33 share one number.
  Rejected: a minor version that old readers may ignore (needs readers that tolerate unknown members, which the
  trust checks rightly refuse).
- **Files:** `transfer/manifest.py` (after M-3 step a), `config.py`, `tests/test_transfer.py`,
  `tests/fixtures/archive-schema.json`, `docs/loaf/transfer.md`.
- **Acceptance test, first:** the snapshot test fails when a member is added without a new format number; a plain
  manifest of format 8 is not read as encrypted once the registry decides.
- **Size and risk:** M; the format number rises once more in v0.19.0 (with Core functionality 3).

### M-15 Golden archives

- **Decision (SE):** each release from v0.19.0 on adds to `tests/fixtures/archives/` a small synthetic export of its
  format, plain and encrypted with a test password: one chat, one account, one tiny fake model blob, settings, under
  100 KiB each, written by that release's own `loaf export`. The tests import each fixture that the registry marks as
  read, into a disposable namespace, and check the content; for each fixture marked as not read, the refusal names the
  format and the launcher of its export folder. The fixtures of v0.18.0 (formats 7 and 8) are made once with the
  released v0.18.0 executable.
- **Files:** `tests/fixtures/archives/`, `tests/test_transfer.py` (baseline: manifest and refusal), a Docker test
  for the import itself.
- **Acceptance test, first:** the refusal test for a format 7 fixture once the format rises.
- **Size and risk:** M; fixtures must never hold real secrets (test password, fixed test keys).

### M-16 Read the previous format before v1.0

- **For the author:** GEN-4 and development.md ("Backward compatibility is prohibited before version v1.0.0") rule out
  reading older archives. Today that is what makes every format change an upgrade step. The launcher carried in each
  export folder keeps old exports importable, and M-14, M-15 and M-17 make changes visible and tested without a
  shim. **Recommendation:** one narrow exception: each release also imports the format of the release before it
  (N-1), through one conversion function in `transfer/manifest.py`, tested by M-15's fixtures. Meanwhile the work
  goes on without it.

### M-17 Upgrade rehearsal from the real previous release

- **Decision (SE):** the Debian upgrade check installs the released previous package (from the release assets, its
  signature and hash checked, cached under `data/tests/cache`), seeds a deployment (settings, a Luntu account, an Open
  WebUI account and chat, a research record), upgrades to the candidate, and checks that settings and accounts stay,
  that the new image pins are offered (not silently adopted), and that the previous release's export imports with its
  carried launcher. The same rehearsal runs for the standalone executable. The repack of the built package stays for
  the package's own maintainer scripts.
- **Files:** `tests/debian_package_checks.sh`, `tests/test_debian.py`, `tests/release_handoff.py` (standalone).
- **Acceptance test, first:** the rehearsal fails when the candidate refuses the previous release's settings file.
- **Size and risk:** L; needs the `network` part once to fetch the previous release, then the cache; the first real
  pair is v0.18.0 to v0.19.0.

### M-18 Safety export before a one-way upstream migration

- **For the author:** Open WebUI and ClickHouse convert their data at the first start of a new version and cannot go
  back (upgrade to v0.17). **Recommendation:** when Luntu's *Adopt and rebuild* or `loaf build` adopts a new pin of
  such an image, loaf first writes an export of the affected types (`chats`, `telemetry`) into the exports folder with
  the current launcher; a failed export stops the adoption. It reuses tested export and import paths, and the carried
  launcher restores it. It costs the size of the chat database per adoption. Needs the author: it adds behaviour to the
  approved pin adoption ([image-pin-upgrade.md](done/image-pin-upgrade.md)).

### M-19 Schema version of the settings database

- **Decision (SE):** `store.py` sets `PRAGMA user_version` to a schema number and migrates by number instead of probing
  columns; a loaf that finds a higher number than it knows opens the database read-only and refuses changes with the
  release that wrote it. This protects the case of M-15 and M-17 where an older launcher meets a newer database.
- **Files:** `src/loaf/store.py`, `tests/test_vault.py` or `tests/test_secrets.py`.
- **Acceptance test, first:** a database with a higher `user_version` is refused for writing and named.
- **Size and risk:** S; the first start after the upgrade sets the number on existing databases.

## Operation and failure resilience

### M-20 Free space before a transfer, and in `loaf status`

- **Decision (SE):** export compares its estimate (`backups.create_part_sizes`, the size probe) with the free space of
  the target folder, import compares the archive's volume members with the free space of Docker's data root (measured
  by the disposable probe container that readiness already uses) and its staging folder; both refuse before any change
  when less than the need plus 5 % is free, with the numbers, and `--force` is not offered. `loaf status` and
  Luntu's system summary add a storage line: free space of the Docker data root and of the data folder, a warning under
  10 GiB or 5 %.
- **Files:** `transfer/export.py`, `transfer/restore.py`, `readiness.py`, `tests/test_transfer_failures.py`,
  `tests/test_readiness.py`.
- **Acceptance test, first:** an import whose members exceed a mocked free space is refused and leaves the volumes
  untouched (the existing full-disk test then proves the late failure still rolls back).
- **Size and risk:** M; an estimate too high refuses a transfer that would fit: the margin is small and the message
  names the numbers.

### M-21 `loaf status` fails on an unhealthy or restarting service

- **Decision (SE):** preflight fails when an enabled service that runs is `unhealthy`, or restarted three or more times
  in the last ten minutes; `starting` is a warning. It reads the health and restart count that `compose ps` and
  `docker inspect` already return. Model content stays out of status (item 2, STS-1); M-22 is the check for it.
- **Files:** `readiness.py`, `tests/test_readiness.py`.
- **Acceptance test, first:** mocked `compose ps` with an unhealthy `open-webui` fails preflight and names it.
- **Size and risk:** S; a service that is slow to become healthy fails status for a while, which is then true.

### M-22 Model check on demand

- **For the author:** `loaf models verify [NAME]` (and a button on Luntu's Models page) streams every blob of the
  chosen models through the SHA-256 hasher of item 32, in a network-less helper, and names damaged ones with the way to
  replace them. **Recommendation:** yes; it answers the review's "status passes with a damaged model" without making
  status slow. Needs the author: a new command and a requirement beside STS-1.

### M-23 Log limits (refines item 11)

- **Decision (SE):** every service of every compose file gets the `local` log driver with `max-size: 10m` and
  `max-file: 3` through one `x-logging` block in `compose.yml`; the runner's workers (`template.py`) get `20m` and `3`,
  since the training logs are also kept in the run folders. The terminal provisioner keeps its smaller values. A test
  parses every compose file and the worker template and fails on a service without `logging`. Rejected: `json-file`
  with limits (larger on disk, no compression); a setting per service (no one asked for it).
- **Acceptance test, first:** the parse test fails on today's files.
- **Size and risk:** S; older log lines than about 30 MB per service are gone, which the troubleshooting guide says.

## Inference flexibility

### M-24 An inference seam beside Ollama (later)

Ollama is the only inference server, and RUI-6 says it is never wrapped. Document search in chat (item 35, KNW-1 to
KNW-5) does more for the score than a second server. **Recommendation for later:** after K1 and the knowledge base,
an optional OpenAI-compatible connection in Open WebUI to a second local server (llama.cpp or vLLM), configured
through settings, with its own image pin and test; no change to the Ollama path.

## Risks

- **The split and the behaviour items at the same time.** Items 32, 33 and 34 touch the same functions. The order above
  puts each behaviour item after the split step of its file; the team lead holds the file ownership.
- **Move-only claims that are not.** `check-move.py` reports every changed body, so a review reads only those.
- **Longer releases.** M-9 adds a full run on the tagged tree; M-17 one upgrade rehearsal. Both are bounded by the
  rerun rule and the cache.
- **Format churn once more.** M-14 raises the format in v0.19.0 one last time under the old scheme; afterwards the
  snapshot makes each rise deliberate.
- **Not verified here:** the baseline's Docker calls (M-2), the old launcher on a new database (M-19), the extra minute
  of M-13. Each package's first test shows it.

## Questions for the author

1. **Release gate (M-9):** approve the required parts, "no failure and no skip on the tagged tree", and the rerun rule,
   as wording in `testing.md` *Check a release candidate* and `releases.md` *Quick release*?
2. **Default worker (M-10):** test the default `cuda-slim` worker, beside `cpu` and `cuda` (about 9 GB more kept) or
   instead of `cuda`? This changes test-images decision 1.
3. **Archive compatibility (M-16):** keep GEN-4 for archives (only the carried launcher reads older exports), or allow
   reading the previous format from v0.19.0 on?
4. **Safety export (M-18):** write an export of `chats` and `telemetry` before adopting a new Open WebUI or ClickHouse
   pin?
5. **Model check (M-22):** add `loaf models verify` and the Models page button, with a requirement beside STS-1?
6. **Regression rule (M-11):** approve "every fix names its regression test, which fails on the faulty code" in
   `development.md`?
7. **Review register (M-8):** who reviews, and should the release notes state the reviewed share of the critical paths?

Meanwhile M-1 to M-8, M-11's check, M-12 to M-15, M-17, M-19 to M-21 and M-23 can go on: none needs an answer.
