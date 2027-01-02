# Test selection: semantic groups, parts and runtime limits

[Project overview](../../../README.md) · [Verification guide](../../specification/testing.md) ·
[CLI reference](../../loaf/cli-help.md#test) · [Requirements](../../specification/requirements.md#12-verification)

2027-01-01 · **System engineer decision and drafted specification wording.** The author approved the wording on
2027-01-01; it is in `requirements.md` (CFG-8 "the test settings", a new VER-3), `testing.md` (*Run the baseline*,
*Suites and their order*, *README test badges*) and `AGENTS.md`. The implementation follows the design with the
developer's recorded deviations: runtime limits count the class and module fixtures a test needs, runtime options
without a part word keep `baseline` and `slow`, and a test in no group runs as "Unregistered tests". The text below is
the draft as reviewed.

## The author's orders

1. Regroup all tests. Tests slower than 0.5 s become optional, all tests are grouped semantically, the system
   engineer proposes the groups, every other test goes into the fast suite.
2. Add `loaf test` arguments that run all tests up to a threshold: `--max-total-runtime 300s` (sorted by runtime, up to
   a total of 300 s) and `--max-runtime 500ms` (each test up to 500 ms), and a few more as appropriate. The optional
   suite environment variables become parts, as in `loaf run`. The default is the baseline.

## Decision

Every test has two independent properties, both fixed in code:

- its **group**: what it verifies. One of eleven groups, by module or class, in `testgroups.py`.
- its **part**: what it needs. `baseline` (Docker-free host, at most 0.5 s on the reference host), or one of seven
  optional parts: `slow`, `docker`, `network`, `cpu`, `gpu`, `browser`, `power-loss`.

`loaf test` runs the baseline. Part words add optional tests, group words and test names narrow the selection, and the
runtime options filter it by the measured runtimes. The eight `RUN_*_TESTS` variables, the eight `[tests] run_*_tests`
settings and `loaf test --cpu` are removed without replacement (GEN-4, no compatibility before v1.0.0).

Why fixed in code and not derived from the measurements: `data/tests/runtime_measurements.json` is ignored by git and
differs from host to host, so a derived default would select other tests on CI than on the reference host, and a test
would change suite because a host was busy. The runtime options are the place for host-dependent selection; the default
stays reproducible. This follows Bazel, whose test `size` is declared and whose runner only *warns* when a declared size
does not fit the measured runtime (`--test_verbose_timeout_warnings`).

### Groups

Counts and summed runtimes per group and part, from the branch's measurements, else main's full run of 30 December.
Each cell: tests / summed runtime. 46 tests have no measurement yet (41 in `test_luntu_lotse`, 5 in research units);
they are fast units and counted as baseline. Class and module fixtures (image builds, model downloads) are not in
these sums.

| # | Group | Title | baseline | slow | docker | network | cpu | gpu | browser | power-loss |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | `config` | Configuration and credentials | 97 / 7.1 s | 4 / 5.5 s | – | – | – | – | – | – |
| 2 | `setup` | Setup and deployment | 127 / 3.2 s | 1 / 0.6 s | 37 / 34 s | – | – | – | – | – |
| 3 | `cli` | Command line | 95 / 3.2 s | – | – | – | – | – | – | – |
| 4 | `models` | Models and inference | 69 / 0.8 s | – | 2 / 33 s | 1 / 0.9 s | 6 / 2.3 min | 6 / 4.4 min | – | – |
| 5 | `services` | Chat services and tools | 115 / 1.8 s | 1 / 1.2 s | 14 / 6.0 min | 1 / 2.1 min | – | – | – | – |
| 6 | `luntu` | Luntu gate and operations | 263 / 15 s | 12 / 13 s | – | – | – | – | – | – |
| 7 | `research` | Research and training | 568 / 23 s | 21 / 18 s | – | – | 6 / 4.4 min | 6 / 2.1 min | – | – |
| 8 | `lotse` | Lotse | 57 / 0.1 s | – | – | – | – | – | – | – |
| 9 | `transfer` | Archives, export and import | 151 / 18 s | 8 / 8.6 s | 10 / 46 s | – | – | – | – | 2 / 87 min |
| 10 | `packaging` | Packaging, release and documentation | 99 / 7.2 s | 16 / 16 s | 4 / 92 s | – | – | – | – | – |
| 11 | `workflow` | User workflow in a browser | – | – | – | – | – | – | 6 / 18 min | – |
| | | **Total: 1805 tests** | **1641 / 80 s** | **63 / 62 s** | **67 / 9.4 min** | **2 / 2.1 min** | **12 / 6.8 min** | **12 / 6.5 min** | **6 / 18 min** | **2 / 87 min** |

The 1635 measured tests of at most 0.5 s sum to 1.5 min; 40 of them need Docker, so they stay in an optional part.
The 124 slower tests sum to 130 min: 63 need only the host (`slow`, 62 s), 61 need Docker, a GPU, the internet, a browser
or a virtual machine. The baseline is 1641 tests and 80 s of test time, the research units included.

| Group | Modules and classes |
| --- | --- |
| `config` | test_secrets, test_vault, test_exportcrypt, test_config |
| `setup` | test_installcache, test_deployment, test_cleanup, test_cleanup_dist, test_locks, test_setup, test_readiness; test_docker: ComposeContractTests, BuiltImageTests, ShellHelperTests, DockerTests |
| `cli` | test_launcher, test_cli_dispatch, test_integrations, test_completion, test_docker.CommandRunnerTests |
| `models` | test_acceleration, test_models, test_docker.ModelScratchTests, test_catalog, test_docker_gpu |
| `services` | test_open_webui_filter, test_terminal_server, test_mcpo, test_mcpo_docker, test_mcpo_payload, test_mcpo_runtime, test_packagelocks, test_basepull, test_docker_native_accounts, test_docker.OptionalServiceContractTests |
| `luntu` | test_host_commands, test_luntu_gate, test_guard, test_commands, test_backups, test_dockerproxy, test_proxypolicies |
| `research` | test_research, test_training, test_swift_export, test_luntu_autobatch, test_luntu_backend, test_luntu_presets, test_luntu_runner, test_dataprep, test_docker_swift |
| `lotse` | test_lotse, test_luntu_lotse |
| `transfer` | test_resources, test_transfer, test_restore_destinations, test_restore_secrets, test_transfer_failures, test_interrupted_import, test_power_loss |
| `packaging` | test_documentation, test_release, test_inventory, test_requirements, test_signing, test_signing_executable, test_package, test_debian, test_testing_runner, test_testdeps |
| `workflow` | test_browser_workflow |

Changes against today: *Research and training* is no longer opt-in; Lotse gets its own group; the Docker contracts
join the subject they check instead of a "Docker" group; the catch-all *Other checkout tests* goes: a test that maps to
no group fails the registration test.

### Parts

| Part | Needs | Replaces | Tests | Badge |
| --- | --- | --- | ---: | --- |
| `baseline` | the Docker-free host and the test packages; ≤ 0.5 s | default `loaf test` | 1641 | `baseline` |
| `slow` | the same host; > 0.5 s | part of `RUN_RESEARCH_TESTS` | 63 | `slow` |
| `docker` | Docker Engine, Compose, built images, `dpkg-deb`; no internet | `RUN_DOCKER_TESTS`, `RUN_TERMINAL_SERVER_TESTS` | 67 | `docker` |
| `network` | internet (Hugging Face, npm, PyPI); MCPO also Docker | `RUN_CATALOG_TESTS`, `RUN_MCPO_TESTS` | 2 | `network` |
| `cpu` | Docker, images, model serving and the research worker on the CPU | `RUN_CPU_TESTS`, `--cpu` | 12 | `cpu` |
| `gpu` | the same on the configured GPU | `RUN_GPU_TESTS` | 12 | `gpu` |
| `browser` | Docker, an NVIDIA GPU, internet, Chromium | `RUN_BROWSER_TESTS` | 6 | `browser` |
| `power-loss` | a virtual machine (QEMU), internet for the first build | `RUN_POWER_LOSS_TESTS` | 2 | `power-loss` |

A test is in exactly one part: the one that names what it needs most; the part's prerequisites (`testdeps.py`,
`--check-deps`) cover the rest, so `gpu` implies Docker. The badges follow the parts, because a run selects parts:
a run that ran a whole part refreshes its badge, the README shows eight. The groups appear in the test record as rows
of a group × part table. `network` is a part of its own although it holds two tests, because loaf targets offline
hosts: `loaf test all -network -browser -power-loss` is the full check of an air-gapped host.

### Marking a test

- The group is a selector in `testgroups.py`, by module or class, as today. A class never straddles two groups.
- The part is a decorator beside the test, on a method or a class: `@optional("slow")`, `@optional("docker")`. 40
  classes mix baseline and slower tests (for example `test_transfer.TransferTests`: 84 fast, 4 slow), so class
  selectors would need per-method entries in a table far from the code. A decorator is what Django (`@tag`) and
  pytest (`@pytest.mark`) use. No decorator means baseline.
- The decorator replaces every `@skipUnless(os.environ["RUN_…"] …)`. The runner **deselects** what the selection
  leaves out: such tests are not reported as skipped and do not count. In a plain `python -m unittest` run, a test of a
  resource part skips at call time (method and `setUpClass`) with `Run: loaf test docker tests.test_docker`; `slow`
  tests run. The runner enables the parts in-process, so no environment variable is left.
- **Drift check.** After every run, and in `--dry-run`, loaf prints a note for each baseline test whose moving mean
  exceeds 1.0 s and each `slow` test below 0.25 s: twice and half the 0.5 s limit, so that a test near the limit does
  not flap. The developer moves the decorator. A baseline test, `test_testgroups`, checks that every discovered test
  is in one group, that every part name is known and that no test module still reads a `RUN_*_TESTS` variable.
- The capability score used for unmeasured tests moves from the group to the part (the rounded medians of the
  measurements: baseline 0.02 s, slow 0.8 s, docker 0.5 s, network 60 s, cpu 30 s, gpu 25 s, browser 190 s,
  power-loss 2600 s), because a semantic group now mixes 0.01 s units with 4-minute workflows.

## Command line

```text
loaf test [OPTIONS] [last|failed|PART|GROUP|TEST ...]
```

| Word or option | Selects |
| --- | --- |
| *(none)* | `baseline` |
| `baseline`, `slow`, `docker`, `network`, `cpu`, `gpu`, `browser`, `power-loss`, `all` | the tests of these parts; `all` is every part |
| `+PART`, `-PART` | the setup-part syntax (`PART_SELECTION_HELP`): `loaf test all -power-loss` |
| `config`, `setup`, … `workflow` | narrows to these groups; without a part word, their baseline: `loaf test lotse`, `loaf test research all` |
| `test_MODULE[.CLASS[.METHOD]]` | narrows to these tests; without a part word, in every part, since a named test is asked for: `loaf test test_debian` |
| `last` | repeats the most recent `loaf test` that had words or runtime options, alone |
| `failed` | runs the tests that failed or erred in the most recent run, alone (pytest `--last-failed`) |
| `--max-runtime DURATION` | each test with an estimate ≤ DURATION |
| `--min-runtime DURATION` | each test with an estimate > DURATION; with the same value the complement of `--max-runtime` |
| `--max-total-runtime DURATION` | the tests sorted by estimate, fastest first, while the running sum stays ≤ DURATION |
| `--dry-run` | prints the selection (group × part counts, predicted time, drift notes); `-v` lists each test and its estimate |

`DURATION` is a number with `ms`, `s`, `min` or `h`, a bare number counts as seconds: `500ms`, `0.5s`, `5min`, `1h`.

Rules:

1. **Selection** = (parts) ∩ (groups, default all) ∩ (test names, default all). Parts default to `baseline`, or to
   `all` when test names are given. Part, group and test names are disjoint sets of words.
2. **Runtime options filter the selection.** They apply in this order: `--min-runtime`, `--max-runtime`,
   `--max-total-runtime`. Given **without a part word**, they start from `all` minus the parts whose prerequisites
   this host lacks (`testdeps.check`), and print which parts they left out. So `loaf test --max-total-runtime 300s`
   is "as much of everything as fits into 300 s on this host", as the author asked, and never fails on a missing GPU.
   With part words, nothing is left out: a named part that lacks a prerequisite fails in *Test Precondition*.
3. **Estimates** are the moving means in `runtime_measurements.json` (`save_measurements`, a quarter of the weight on
   the newest sample). An unmeasured test counts with its part's score times the host factor, so it is included by
   `--max-runtime 500ms` when it is a baseline test. `--dry-run` marks estimated tests.
4. `--max-total-runtime` takes a prefix of the sorted list (ties by test id) and stops at the first test that does not
   fit: the largest number of tests within the limit, and predictable. Class and module fixtures are added once per
   selected class from their own measurement ([step 3](#implementation-steps)).
5. The run order does not change: the selection runs baseline first, then the optional parts, each in group order and
   fastest first within a group; independent optional parts run in parallel with `[tests] jobs`.
6. `--badges` refuses runtime options, groups, test names and `failed`: a badge counts whole parts only.
7. `--cpu` leaves `loaf test`: the part `cpu` replaces it, and `gpu` is never switched off by another word.

On the measurements of this branch, with every prerequisite present: `--max-total-runtime 60s` runs 1586 tests,
`300s` 1773, `1800s` 1798 of 1805; `--max-runtime 500ms` runs 1681 (the baseline, 40 fast Docker tests).

### Considered and left out

| Option | Why not now |
| --- | --- |
| `--shard K/N` (pytest-split, nextest `--partition`) | CI runs the baseline in about 1.5 min on one runner; the long parts need one host's GPU or VM and the GPU lock |
| `--timeout` per test (Bazel timeouts) | `unittest` has no per-test timeout; a watchdog thread or signal is not small, and the Docker helpers have their own |
| `--changed` (tests of changed files) | needs a file-to-test map; the baseline is fast enough to run whole |
| `--fastest N`, `--slowest N` | `--max-total-runtime` and `--min-runtime` cover them in the unit that matters, time |
| `-k PATTERN` | test names as words do it without a second matching syntax |

### Adopted practice

| Source | What this design takes |
| --- | --- |
| [CPython regrtest `-u`](https://github.com/python/cpython/blob/main/Lib/test/libregrtest/cmdline.py) | optional tests by the resource they need, off by default, `all` and `-NAME` exclusion (`-uall,-gui`) |
| [Google test sizes](https://testing.googleblog.com/2010/12/test-sizes.html), [Bazel test encyclopedia](https://bazel.build/reference/test-encyclopedia) | a declared class per test, fixed in code; the runner warns when the measurement contradicts it, it does not reclassify |
| [Django `--tag`/`--exclude-tag`](https://docs.djangoproject.com/en/stable/topics/testing/tools/#tagging-tests), [pytest markers](https://docs.pytest.org/en/stable/how-to/mark.html) | a decorator on a method or a class marks it |
| [cargo-nextest filtersets](https://nexte.st/docs/filtersets/) | sets of tests combined by union within a kind and intersection across kinds; filtering before partitioning |
| [pytest-split](https://pypi.org/project/pytest-split/) | stored durations, the average for a test that has none |
| [pytest cache `--lf`](https://docs.pytest.org/en/stable/how-to/cache.html), [`--durations-min`](https://docs.pytest.org/en/stable/how-to/usage.html) | `failed`; a runtime threshold as a selection option |

## Implementation steps

For one developer (*backend*), area CLI and deployment. Acceptance test, written first: the new
`test_testing_runner` and `test_cli_dispatch` cases of steps 4 to 6, and `loaf test --dry-run` printing 1641
baseline tests on this branch.

1. **`testgroups.py`.** Replace `Group.switch` and the two tables by one `GROUPS` table (id, title, selectors) in the
   order of the group table, and a `PARTS` table (name, score, badge title, prerequisite suite). Add
   `optional(part)`: sets `loaf_part` on a method or class and wraps the test methods and `setUpClass` of a resource
   part with a call-time skip unless `testgroups.ENABLED` holds the part. Add `part_of(test)` (method, then class,
   else `baseline`) and keep `find_group`; drop the *Other checkout tests* fallback.
2. **Mark the tests.** Replace every `RUN_*_TESTS` read and `skipUnless` in `tests/` (docker_support, test_docker,
   test_docker_gpu, test_docker_swift, test_luntu_runner, test_dataprep, test_debian, test_acceleration,
   test_transfer_failures, test_restore_destinations, test_package, test_docker_native_accounts, test_terminal_server,
   test_mcpo, test_catalog, test_browser_workflow, test_power_loss) by `@optional(...)`, and mark the 63 `slow` tests
   listed in the [appendix](#appendix-the-slow-tests). Keep
   `POWER_LOSS_RESETS`, `GPU_BACKEND`, `LOAF_TEST_JOBS`: parameters, not switches.
3. **`testing.py`.** `select(tests, measurements, parts, groups, names, min, max, total, available)` implements the
   rules above and returns the tests and the left-out parts; `grouped_suites` orders baseline, then parts; remove
   `skip_switched_off`; scores per part; record class and module fixture time under `MODULE.CLASS.setUpClass` and add
   it to predictions; write `failed.json` and `last.json` beside `runtime_measurements.json` (CFG-9); the drift note;
   `parallel_groups` uses the resource parts instead of `END_TO_END_GROUPS`; `dry_run` output.
4. **`cli.py`.** Usage `[last|failed|PART|GROUP|TEST ...]`; parse words into the three sets with `parsed_selection`
   (add `"test"` to `SELECTABLE_PARTS` so `-power-loss` is a word); the three duration options with a `duration()`
   parser in `config.py` (reject negative, NaN, unknown units); refuse `last`/`failed` with other words, `--badges`
   per rule 6; drop `--cpu` for `test` (and from the `check_other_options` message); pass the selection to
   `TEST_RUNNER` as one JSON argument; drop the `TEST_FLAGS` loop and the `--cpu` env update in `run_tests`;
   `CommandHelp` for `test` with the words and options.
5. **`config.py`, `cli.ini`.** Remove the eight `run_*_tests` settings from `Settings`, `TEST_FLAGS`, the packaged and
   the fixture `cli.ini`; keep `jobs`, `log_file`, `allow_legacy_terminal_bridge`, `use_memory_tmp`, passed as today.
6. **`testdeps.py`, `badges.py`.** Suites keyed by part (`baseline` absorbs `cli` and `research`, whose `aiohttp`
   the baseline already needs); drop `flag` and `enabled`. `BADGES` keyed by part; the record entry lists the parts
   and a group × part table; remove the old `cli`, `inference`, `core`, `optional`, `research` SVGs.
7. **Tests.** Update test_testing_runner (switched-off group → deselected part; selection rules; durations; `last`,
   `failed`; `--max-total-runtime` prefix; unmeasured estimates; drift note), test_cli_dispatch (words, refusals,
   no `--cpu`), test_config (no flags in the child environment), test_testdeps, test_package's skip fixtures; add
   test_testgroups (step 1 checks).
8. **CI and scripts.** `verify.yml`: drop the `RUN_*` env block; `loaf test baseline slow -v` (keeps what
   `RUN_RESEARCH_TESTS=1` covered); the Debian step `loaf test test_debian -v`.
9. **Documentation** (documentation writer; the specification files after the author's approval):
   `docs/loaf/cli-help.md#test` (the only place of the options); `docs/specification/testing.md` (*Run the fast suite*:
   "Every baseline test finishes within 0.5 s on the reference host and needs no Docker"; *Suites and their order*:
   the two tables above; every `RUN_…=1 loaf test` example becomes a part word; *README test badges*: eight badges);
   `docs/loaf/configuration.md` (drop the eight rows), `docs/luntu/research.md`, `docs/loaf/terminal-server.md`, `docs/loaf/launcher.md`,
   `docs/loaf/releases.md`, `docs/loaf/upgrade.md`; README badge block; `AGENTS.md` role rules (the fast test command without
   `RUN_DOCKER_TESTS=0`, the verification line: `loaf test` baseline under 0.5 s a test, parts instead of the
   variables). `requirements.md`: CFG-8 "the switches for tests" becomes "the test settings"; new
   **VER-3** "A test is *baseline* when it needs only the Docker-free host and takes at most 0.5 s on the reference
   host; every other test belongs to one optional part. `loaf test` runs the baseline; the classification is fixed in
   the code." Release notes entry.
10. **Records.** The team lead notes the system engineer decisions in `docs/records/development.md`; verification
    runs `loaf test`, `loaf test all -power-loss --dry-run` and `loaf test slow` and records them; the author's next
    `loaf test all --badges` on the reference host creates the eight badges.

## Questions for the author

1. **Groups.** Eleven groups as tabled, with Lotse on its own and the Docker contracts inside their subject? Or should
   the README show one badge per group instead of one per part?
2. **Limit.** 0.5 s on the reference host, with the drift note at 1.0 s and 0.25 s? Six baseline tests measure between
   0.45 and 0.5 s, and 13 `slow` tests below 0.6 s.
3. **Thresholds alone** start from every part this host can run (rule 2). Or from the baseline, so that only
   `loaf test all --max-total-runtime 300s` reaches Docker?
4. **`[tests]` default.** No setting replaces the switches; `loaf test last` repeats a selection. Or a
   `[tests] parts = baseline` default for hosts that always run `docker`?
5. **CI** runs `baseline slow` on every push (2.4 min of test time instead of today's research units). Agreed?
6. **Specification**: approve the drafted wording of VER-3, CFG-8 and the `testing.md` sections in step 9.

## Appendix: the slow tests

The classification was computed by discovering the suite with the branch's venv, mapping each test with the group
table, and taking the branch's measurement, else main's (`/prj/loaf/data/tests/runtime_measurements.json`, 30
December). Tests that are skipped without the `RUN_*_TESTS` variables need Docker or more and go to their resource
part. These 63 Docker-free tests measured over 0.5 s and get `@optional("slow")`:

| Class | Tests |
| --- | --- |
| `test_backups.PortableSecretTests` | `test_former_export_passwords_work_while_the_secrets_are_encrypted`, `test_only_passwords_that_people_enter_leave_also_when_they_are_encrypted`, `test_the_export_password_names_only_an_account_whose_password_makes_it`, `test_the_first_start_takes_the_passwords_and_removes_their_file` |
| `test_config.ConfigTests` | `test_only_an_active_repository_uri_overrides_the_generated_source` |
| `test_guard.GuardHttpTests` | `test_accounts_api_permissions_and_rules`, `test_audit_trail_records_actions_without_secrets`, `test_health_gate_authentication_and_blocked_accounts`, `test_me_permissions_and_password`, `test_system_views_permissions_and_secrets` |
| `test_interrupted_import.InterruptedImportTests` | `test_a_closed_terminal_puts_the_old_data_back`, `test_a_kill_leaves_the_old_data_for_the_next_attempt`, `test_a_signal_after_the_new_data_was_written_puts_the_old_data_back`, `test_the_stop_of_the_guard_puts_the_old_data_back` |
| `test_luntu_backend.EventTests` | `test_a_finished_run_replays_its_log_metrics_and_ends`, `test_a_running_run_streams_new_lines_until_it_ends` |
| `test_luntu_backend.OnlineDownloadTests` | `test_a_download_streams_the_runners_log` |
| `test_luntu_backend.SourceFolderTests` | `test_a_running_prepare_shows_its_progress_in_runs_sources_and_events` |
| `test_luntu_backend.TrainingWorkflowTests` | `test_a_viewer_reads_the_runs_of_other_accounts` |
| `test_luntu_gate.ForwardingTests` | `test_a_failed_sign_in_holds_its_slot_through_the_delay`, `test_an_unknown_account_and_a_wrong_password_look_alike`, `test_only_signed_in_requests_reach_luntu_and_carry_the_signed_account` |
| `test_luntu_runner.DockerClientTests` | the whole class (2) |
| `test_luntu_runner.RunnerQueueTests` | `test_a_memory_guard_stops_a_spilling_attempt_and_halves_the_batch` |
| `test_luntu_runner.SchemaClassificationTests` | `test_the_fixture_matches_the_schema_of_the_worker_image` |
| `test_package.PackageTests` | `test_badges_refresh_only_groups_with_executed_tests`, `test_console_and_module_help_match_outside_checkout`, `test_empty_suite_is_reported_as_unsuccessful`, `test_explicit_model_ini_replaces_the_project_default`, `test_explicit_project_directory_works_from_another_directory`, `test_non_verbose_testing_reuses_timings_keeps_skips_and_prunes_removed_cases`, `test_part_selection_accepts_signed_names_with_interspersed_options`, `test_test_command_preserves_failure_status_and_traceback`, `test_test_jobs_environment_must_be_positive`, `test_test_log_path_can_be_configured`, `test_test_preconditions_gate_only_enabled_workflows`, `test_there_is_no_docker_project_link_to_create`, `test_unmeasured_tests_get_a_host_scaled_estimate`, `test_unusable_ini_fails_before_any_steps`, `test_verbose_levels_show_suites_then_test_names`, `test_verbose_reports_end_with_a_total` |
| `test_readiness.ReadinessTests` | `test_status_checks_both_profiles_and_recognizes_the_deployments_port` |
| `test_swift_export.RegisterScriptTests` | the whole class (12) |
| `test_terminal_server.RunnerTests` | the whole class (1) |
| `test_transfer.TransferTests` | `test_backup_writes_a_typed_archive_and_restore_applies_every_type`, `test_encrypted_exports_open_only_with_their_password`, `test_no_terminal_server_backup_restores_without_the_terminal`, `test_types_and_aliases_select_members_and_terminal_adds_webui` |
| `test_vault.CostTests` | `test_the_hash_and_the_key_have_the_same_cost` |
| `test_vault.GuardTests` | `test_the_export_password_follows_the_own_password` |
| `test_vault.StoreTests` | `test_the_export_password_comes_from_an_administrator` |
