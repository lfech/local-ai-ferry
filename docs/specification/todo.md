# ToDo list for development

## Core functionality

License automation (author approval 2027-01-01), after the upstream image upgrade, in this order; shaped by the
license review's gap list:

1. Consistency tests in `loaf test`: the versions in `THIRD_PARTY_NOTICES.txt`, Luntu's licenses page, the tested
   versions in `configuration.md` and `docs/loaf/images.md` match the pins in `config.py` and the Dockerfiles.
2. License inventory and policy: Syft beside Grype in `scripts/vulnerability-scan.py` (SBOM with licenses per image
   and for the lock files), and a policy file that classes each license (permissive, weak and strong copyleft, AGPL,
   not redistributable, unknown = fail) with its duty.
3. Source manifest in exports: the package list of each image stored at build time; `loaf export` adds a
   `SOURCES.md` with exact versions, source links (`snapshot.debian.org`, upstream tags) and the written offer.
4. License texts in the recipes: copy the texts that `docs/loaf/images.md` 4.2 lists as missing into
   `/usr/share/doc/<name>/` of each image, then shorten that table; a test keeps them present.

## v0.19.0

Findings of an outside code review of v0.18.0 (2027-01-02), each checked against the code:

1. Model archives: `validate_model_layers` in `transfer.py` checks that each layer blob exists and has its declared
   size, but does not hash it against its `sha256:` name; only the manifest blobs are hashed. The archive's own
   member hashes catch corruption, not a crafted archive with consistent outer hashes. Hash every config and layer
   blob while it streams through the validation, and refuse a mismatch before Docker state changes.
2. MS-SWIFT arguments fail open on a new worker image: the runner takes the accepted arguments from the image's
   schema, and `jobs.py` refuses by a list (`REFUSED`, `REFUSED_PREFIXES`). An argument that a newer MS-SWIFT adds
   (it is hash-locked at 4.6.2 in `swift/requirements.txt`), or the transformers of another vLLM base image chosen on
   Luntu's Images page, is accepted without review. The classified fixture of
   `SchemaClassificationTests` guards this only in the tests, and its image check skips when `loaf/swift:rx` is
   missing, as in the v0.18.0 run. Accept only the arguments that the reviewed classification names `safe`,
   `path` or `restricted`, refuse unclassified ones with a reason, and make the image check use the kept MS-SWIFT
   worker of the Test images step (`test_docker_swift.py`) instead of skipping. The classification then ships in the
   package, while RUI-12 names the test fixture as its place.
3. Non-finite numbers in job arguments: `coerce()` in `jobs.py` refuses NaN and infinity for `float` fields, but its
   `list` branch and the `json` check of `eval_generation_config` accept them; `{"temperature": NaN}` passes
   `validate_arguments()`, and so does `[Infinity]` in a list field. Refuse non-finite numbers recursively in lists
   and JSON values, and the constants `NaN` and `Infinity` when the request body is parsed (`await request.json()` in
   `handlers.py` and `runner_api.py` takes them).
4. Plain exports by default: `[transfer] encrypt_exports` is off, and an export that leaves the host can hold chats,
   the password hashes of Open WebUI's accounts (in its database, part of `chats`), datasets and terminals; the
   Luntu accounts' hashes are in `secrets`, which only an encrypted export holds. Author decision 2027-01-02
   (Issue 36): encrypt exports by default, after the Luntu secrets are encrypted (CFG-5, BAK-4).
5. Release artifacts: the badge run tests the release commit's working tree with locally built images; the Release
   workflow only rehearses an offline handoff with the executable and the Debian package. Run the docker part, at
   least, against the installed wheel, executable and Debian package of the draft before it is published, and record
   it in the verification record.

Findings of a second outside review of v0.18.0 (2027-01-02, reading only), checked against the code where noted:

6. Secret scan of documents (checked): `prepare.py` runs gitleaks on the source folder before Docling converts the
   documents, and the converted text is not scanned again. The global allowlist of `gitleaks.toml` skips `.pdf`,
   `.doc(x)`, `.xls(x)` and image files by path, the other zipped formats that Docling reads (`.pptx`, `.odt`, `.ods`,
   `.odp`) are scanned as compressed bytes (no `--max-archive-depth`), and `--max-target-megabytes 50` skips larger
   files, while documents up to 200 MiB and JSONL files of any size are used. Scan the merged rows once more just
   before they are written, and drop or report a row with a finding; test it with a fake key in a PDF and a Word
   file. Until then, Luntu's "Files with secrets are left out" (`help.ts`) and the guide name the skipped types.
7. Long documents give one example (checked): `build_rows` makes one row per document, and `generate.py` writes one
   question and answer per row from its first `MAX_CHARS = 12000` characters; no guide, help text or job report names
   the limit. Split documents into sections before generating, and report per document how much of it was used.
8. Training promise in the guide (checked): Luntu's guide (`about/guide/+page.svelte`) offers "Teach a model the
   content of my documents" through continued pre-training, while `docs/lotse/reports/rescore-light.md` measured
   essentially no fact gain and `docs/proposals/next-milestone.md` a drop of general ability (0.51 to 0.34). Say in
   the guide and the research guide that training mainly teaches style and format until K1 shows otherwise.
9. Container logs (checked): no compose file sets `logging:`, so Docker's default keeps the logs of the services
   without a limit; only the terminal provisioner sets `max-size` for its containers, and the runner's workers
   (`template.py`) set none. Set a size and file count for every service and worker, and test that each has one.
   Values and check in [M-23](../proposals/maintainability-and-resilience.md#m-23-log-limits-refines-item-9): the
   `local` driver with 10m × 3 for the services through one `x-logging` block, 20m × 3 for the workers; a parse test
   fails on today's files.
10. Restore of chats deletes terminal folders (checked): the terminal guide says that folders of accounts missing
    from replaced Open WebUI data are removed, but neither `loaf import` nor Luntu's restore dialog warns. Warn in the
    confirmation and name the accounts whose folders would go.
11. README corrections (checked): "The checkout enables Open Terminal" contradicts `[open_terminal] enabled = false`
    in the defaults (`config.py`, the checkout's `config/luntu.ini`); and the README does not say that document search
    (knowledge) needs external embeddings and PostgreSQL on the default slim image (`open-webui.md`).
12. Large files (checked): split `cli.py` (5,264 lines) and `transfer.py` (4,501 lines) into smaller modules without
    changing behaviour; the tests patch names of both modules (about 240 `mock.patch.object(cli|transfer, ...)`),
    which move with the code. Plan:
    [M-3](../proposals/maintainability-and-resilience.md#m-3-split-transferpy-refines-item-12) and
    [M-4](../proposals/maintainability-and-resilience.md#m-4-split-clipy-refines-item-12), the packages `loaf.transfer`
    and `loaf.cli` in move-only steps that `scripts/check-move.py` compares by AST, after items 28 and 29 (M-1, M-2);
    items 1, 4 and 10 touch a file only after its step, and mypy's `files` gains the new packages.
13. Checked: `loaf status` passes with a damaged model by design: it checks images, volumes and ports, not model
    content (STS-1), and `release_handoff.py` damages a blob and expects `status` to pass and inference to fail. A
    model damaged before the export is not noticed on import: same cause as item 1, whose hash check also catches it
    on export, where `validate_model_archive` runs too. The v0.17.0 bug that v0.18.0's release notes call "an
    evaluation did not start because its model name was refused" (af3c228, development record 2026-12-29 03:10)
    lay in `export.py` and `promote.py`, which refused base models below `/models/hub`; `test_swift_export.py` runs
    both with such a base. `evaluate.py` accepted `/models/hub/NAME` already, but no test covers its
    `research_model_folder` with it: add one.
14. For the authors: a line-by-line human review of the Docker proxies, the command guard and the import code; and
    whether document search (KNW-1 to KNW-5, RUI-30 to RUI-32; K2 after K1 in `next-milestone.md`) goes ahead of
    further training features, as the review recommends. The record of the review:
    [M-8](../proposals/maintainability-and-resilience.md#m-8-critical-path-register-and-review-freshness-refines-item-14),
    a register `docs/records/review.md` of the critical paths with reviewer, date and file hash, whose documentation
    test warns when a reviewed file changed; after M-3. Who reviews: Issue 45; document search first: Issue 46.

### Code audit of v0.18.0 (2027-01-02)

Auditor findings, reproduced where noted; A-5 and A-6 need the authors (Issues 35 and 37).

15. [A-1] Dataset links (high, reproduced): the prepare and generate workers write `accounts/<account>/<dataset>` at
    `/out` (`luntu/template.py:229`, `:242`), and Luntu's backend reads and writes that folder with plain `open` and
    `Path.write_text` (`datasets.py:73`, `:269`, `:323`, `:336`; `backend.py:502-521`), following links. A worker that
    plants `data.jsonl` and `.dataset.json.part` as links shows and overwrites another account's dataset; a FIFO blocks
    a backend thread. Use `files.open_regular` for every dataset file, `lstat` for `report.json`, `O_EXCL|O_NOFOLLOW` in
    `write_record`, and refuse a `data.jsonl` that is no regular file. Test: the link layout and a FIFO under a
    temporary root; nothing registered, the other file unchanged, no hang (threat model T10).
16. [A-2] Image tags (high, read from code): `saved_image_tags` (`transfer.py:2688-2720`) reads only the tags of
    `manifest.json`, while Docker's containerd image store (default of new Docker Engine 29 installations) names the
    loaded images from the annotations of `index.json`; a crafted `images.tar` can then replace `loaf/luntu:latest` or
    another project's image (RST-2, QA P0-09). Also read `oci-layout`, `index.json` and its nested indexes, refuse names
    outside the allowed set or a disagreement with `manifest.json`, and check the `Loaded image` lines and the IDs of
    the allowed tags after `docker image load`. Test: a tar annotated `loaf/luntu:latest` with a `demo` manifest is
    refused by `check_member`; a real `docker save` round-trips in a test namespace.
17. [A-3] Hard links in volume members (medium, reproduced): `validate_volume_payload` (`transfer.py:2749-2787`) checks
    a hard link's target only for its top folder and `..`, so `data/ledger/copy` linked to a file below `data/settings/`
    in `projects.tar` passes and, merged into the Luntu volume, names the settings database `data/settings/loaf.db`
    (`store.py:29`; password hashes, secrets), which the next plain export of `projects` carries (CFG-5). Accept a hard
    link only to an earlier regular-file member that the type's path filter allows, as `check_checkout_members` does
    (`:1616`). Test: that tar and a link to a later member are refused, a link to an earlier allowed member is accepted.
18. [A-4] Checkout modes (medium, reproduced): `stage_checkout` (`transfer.py:2008-2046`) keeps the archived modes, so
    a checkout exported from a disk that shows 0777 (WSL `/mnt/c`, a FAT stick) arrives world-writable, and any host
    account can change the code that a `docker` group member runs (T14, CFG-4). Mask on import: files 0644 or 0755 by
    the execute bit, directories 0755, never write for others (the group bits of the system deployment are a system
    engineer decision). Test: after staging, no entry has `0o002` (outside a shared directory no `0o020`), and a script
    keeps its execute bit.

### Requirements, tests and workflows (2027-01-02)

Verification findings; the specification parts are in Issues 39 and 48 to 54. V-11 is part of item 38, V-14 of
item 29.

19. [V-1] Traceability: of 191 requirement ids, 34 are named by no test, and `[ ]` ids with code and tests (LTS-1 to 5,
    7, 8; BAK-1, 3, 5 to 7; RST-1, 4, 6; CFG-7; SRV-2; CTL-1 to 14) have no record of what is still open; CFG-1's open
    part (settings layers, `test_deployment.SettingsLayerTests`) has no plan. One pass proposes `[x]` with the test ids
    or names the open part here or in an issue (the checkbox changes: Issue 48). Add a `test_requirements.py` test:
    every `[x]` id is named by a test, every `[ ]` id in this file or `issues.md`; it fails on an id with neither.
20. [V-2] Published ports: `test_docker.py:134` (NET-1, SYS-6) checks only Open WebUI's `host_ip`, while the Luntu gate
    publishes 3002 (`compose.yml:827-830`) and OpenLIT 3001 when insight is on (`:487-490`). Add a baseline test over
    `docker_support.compose_config(profiles=cli.PROFILES)`: the set of published services, loopback for each, and no
    setting for the gate's address; it fails when a new published service appears. Wording: Issue 49.
21. [V-4] Generated locks in the checkout: `git status` shows an untracked `config/datajuicer.lock` (Data-Juicer 1.6.4;
    shipped 1.6.5, `config.py:657`), and `.gitignore` has no `config/*.lock`, so `git add -A` commits it; this
    deployment's `loaf/dataprep` is not the shipped one either. Add the rule; where locks belong is Issue 51. Test: `git
    status` stays clean after `loaf build dataprep` with another version in a disposable namespace.
22. [V-7] Luntu frontend checks: `tests/luntu_browser.py` is "not a unittest; run it by hand", and no part,
    `testing.md` or `verify.yml` runs it, `svelte-check` or `npm run build`; the hand runs used Node 24.24.0, the image
    builds with `node:26.15.1` (`luntu/Dockerfile:7`), and RUI-23 to RUI-29 (`[x]`) rest on them only. Add a part
    (Docker, no GPU, also in CI) that builds the web UI in the pinned Node image, runs `npm run check`, starts `npm run
    mock` and runs `luntu_browser.py` in the Playwright image. Test: it passes, a console error fails it. The
    `testing.md` text: Issue 49.
23. [V-8] Full profiles for a release: `testing.md` ("Check a release candidate") requires `loaf test power-loss
    browser --full`; v0.18.0 ran both small (`docs/records/testing.md:8-30`). Record the omission as a waiver in QA
    P0-16, and let `scripts/release.py` refuse a tag without a full run of the tagged commit (a `test_release.py` case
    shows it). Part of the release evidence of Issue 39 (M-9), beside item 5.
24. [V-9] Hand-edited test record: the v0.18.0 table and the Docker and Baseline badges were "updated by hand"
    (`docs/records/testing.md:12-15`, `verification.md:25-26`), while only `loaf test --badges` writes them (AGENTS.md,
    VER-2). Rerun `loaf test docker baseline --badges` on the release commit, so that badges and entry come from one
    command whose log is kept. A merge rule for reruns: Issue 39.
25. [V-10] Vulnerability check evidence: no `data/vulnerability-scan/` output and no `docs/records/security.md` entry
    for v0.18.0, which changed every image (`development.md:19`); QA P1-19 and `.github/dependabot.yml:5` name a
    `vulnerability-scan.yml` workflow and `docs/records/development.md:64` a `scripts/vulnerability-policy.py`, neither
    of which exists; `scripts/vulnerability-scan.py` and `scripts/upstream-versions.py` have no tests (PKG-6, PKG-7).
    Run and record the scan (Grype version and database), correct P1-19 and the Dependabot comment, add fast tests of
    the policy functions; optionally `release.py` refuses a tag without a scan newer than the last pin change.
26. [V-15] Conditional skips: on Python 3.10 and 3.11 (`verify.yml`) aiohttp and PyNaCl are missing, so `test_guard`,
    `test_vault`, the `test_luntu_*` modules, `test_backups` and `test_proxypolicies` skip; the Debian suite lacks
    PyYAML (`test_dockerproxy.py:15-18`, RUI-10's `ComposeModelTests`); the disk-full cases skip without `unshare -Urm`
    (`test_transfer_failures.py:150-166`); Luntu's Python 3.15 is never tested. Install the test packages on every
    matrix Python or run the Luntu modules in the `loaf/luntu` image, keep a must-run list in `testgroups.py` whose skip
    fails CI (`LOAF_TEST_STRICT=1`), allow user namespaces in CI, add PyYAML to the Debian test dependencies. Test: the
    CI logs of all three jobs show no skip in the must-run list.
27. [V-16] Web search checks: `web_search_live.py` and `web_search_e2e.py` run in no part (`testing.md`, "Web search
    checks"), and CTL-4's offline web search on the local network has no test. Register both as `network` tests and add
    a `docker` test of the offline profile: SearXNG on the `web` bridge reaches a local fixture and no outside address.
    Test: `loaf test network --dry-run` lists them.

### Maintainability and resilience

Work packages of the senior system engineer's
[proposal](../proposals/maintainability-and-resilience.md#work-packages), in its order: M-1, M-2 and M-6 first, then
the split (M-3, M-4 in item 12). M-8 is in item 14, M-23 in item 9; M-9, M-10, M-16, M-18 and M-22 wait on Issues
39, 40, 42, 43 and 44; M-24 is under Future functionality.

28. [M-1] [Patch where defined](../proposals/maintainability-and-resilience.md#m-1-patch-where-defined): tests patch
    104 names of `cli` and 62 of `transfer`, 5 of them only imported there, and a missed patch once ran a real restore
    in the default namespace (development record 2026-12-29 03:10). A test walks the test modules' AST and refuses a
    patch of a name that its module does not define; the 5 move. Test: it reports the 5 on today's tree.
29. [M-2] [V-14] [Tripwires](../proposals/maintainability-and-resilience.md#m-2-tripwires-in-the-test-runner): nothing
    keeps Docker out of the baseline or tests out of the default namespace (`testing.py`, `tests/__init__.py`), and
    VER-1's cleanup rests on each `tearDown`. Add a `docker` shim that fails baseline and `extended` tests, a wrapper
    that refuses the namespace `loaf` in the Docker parts (`docker_support` raises too), and after the last Docker suite
    a check that fails on leftover containers, volumes, networks and `loaf/*:test-TOKEN` images and removes them. Test:
    a baseline `docker ps` fails naming the test; a simulated leftover fails the runner test.
30. [M-5] [Typed operations](../proposals/maintainability-and-resilience.md#m-5-typed-operations-for-the-guard):
    Luntu's guard calls `cli.start_command` and four more with `commands._args`, a `SimpleNamespace` of 11 fields
    (`commands.py:1696`), while `cli.py` reads 59 `args.` attributes. Pass a frozen `RunOptions` and remove `_args`,
    after M-4 step (b), reviewed as a change. Test: no operation takes a namespace; the guard's start, stop, restart,
    build and apply paths pass with mocked Compose.
31. [M-6] [Budgets](../proposals/maintainability-and-resilience.md#m-6-budgets-that-only-shrink): a test with a
    checked-in allowance (`tests/fixtures/budgets.json`) for modules over 1,500 lines and functions over 100, Ruff `C90`
    at 15 with today's excesses ignored, stricter mypy for the new packages. Test: it passes today and fails on a
    synthetic 101-line function.
32. [M-7] [Code map](../proposals/maintainability-and-resilience.md#m-7-code-map): `docs/loaf/code-map.md` with
    purpose, requirement ids, invariants and guarding tests per module, and where decisions live; after M-4.
    `test_documentation` fails on a module of `src/loaf` or Luntu's backend missing from it.
33. [M-11] [Regression test per
    fix](../proposals/maintainability-and-resilience.md#m-11-every-fix-names-its-regression-test): every "Fixed" line of
    a development record entry names its test (`module.Class.test_name`), and `test_documentation` checks that it
    exists; an unknown name fails. The first is item 13's `research_model_folder` test. The rule's wording in
    `development.md`: Issue 41.
34. [M-12] [Model origins × workers](../proposals/maintainability-and-resilience.md#m-12-model-origins--workers): the
    v0.17.0 export and promotion fault had no test of a downloaded model with those workers. One parametrized test of
    train, evaluate, export, promote, register and measure against built, downloaded and research models and their
    checkpoints names a missing pair. First case: `evaluate.research_model_folder` with `/models/hub/NAME` (item 13).
35. [M-13] [Two real
    users](../proposals/maintainability-and-resilience.md#m-13-shared-system-deployment-with-two-real-users): the
    v0.15/v0.16 lock fault is covered by a mocked `os.open` only (`tests/test_locks.py:37-54`). In the power-loss VM
    install the Debian package, set `fs.protected_regular=2`, and let two `docker` group users run `loaf --system run`,
    a locked command and the guard's *Save and apply*, in both orders. Test: it fails with v0.16.0's `locks.lock_file`
    and passes with today's.
36. [M-14] [Archive
    format](../proposals/maintainability-and-resilience.md#m-14-archive-format-encryption-as-a-field-one-registry-a-schema-snapshot):
    encryption is format number 8 (`config.py:35`, `transfer.py:814-824`), so the next plain format would read as
    encrypted. Make encryption a `loaf.json` field from the next format, keep one format registry, a schema snapshot
    `tests/fixtures/archive-schema.json`, and at most one format change per release (shared with Core functionality 3
    and items 1 and 4). Test: a member added without a new format number fails the snapshot test.
37. [M-15] [Golden archives](../proposals/maintainability-and-resilience.md#m-15-golden-archives): no archive of an
    earlier format is a fixture. Each release adds a small plain and encrypted export of its format (test password,
    under 100 KiB) to `tests/fixtures/archives/`, for v0.18.0 made once with its executable; a format the registry reads
    imports, another is refused naming format and launcher. Test: a format 7 fixture once the format rises.
38. [M-17] [V-11] [Upgrade
    rehearsal](../proposals/maintainability-and-resilience.md#m-17-upgrade-rehearsal-from-the-real-previous-release):
    the Debian upgrade check starts from a relabelled copy of the new package (`test_debian.py:31-42`,
    `debian_package_checks.sh:162-200`), CFG-6's terminal key is checked by strings only
    (`test_requirements.py:171-182`) though it lives in the Luntu volume, and no channel is tested from release N-1.
    Install the released previous `.deb` and standalone (hash and signature checked, cached), seed settings, accounts, a
    chat, a secret and a pin, upgrade, and check that they stay, new pins are offered and the old export imports. Test:
    it fails when the candidate refuses the previous settings file or drops the terminal key.
39. [M-19] [Settings schema
    version](../proposals/maintainability-and-resilience.md#m-19-schema-version-of-the-settings-database):
    `store.py:140-152` adds columns by probing, with no `user_version`. Set `PRAGMA user_version`, migrate by number,
    and open a database of a higher number read-only, naming its release. Test: it is refused for writing.
40. [M-20] [Free
    space](../proposals/maintainability-and-resilience.md#m-20-free-space-before-a-transfer-and-in-loaf-status): nothing
    checks it before export or import, and `loaf status` does not show it (only `system.py:187` calls `disk_usage`).
    Refuse before any change when less than the need plus 5 % is free (the export target; Docker's data root and the
    staging folder on import), and add a storage line to `loaf status` and Luntu's summary. Test: an import over a
    mocked free space is refused and leaves the volumes untouched.
41. [M-21] [Unhealthy
    services](../proposals/maintainability-and-resilience.md#m-21-loaf-status-fails-on-an-unhealthy-or-restarting-service):
    `loaf status` judges health only for the insight services (`readiness.py:476-486`). Fail preflight on an `unhealthy`
    service or three restarts in ten minutes, warn on `starting`. Test: a mocked unhealthy `open-webui` fails preflight
    and is named.

### Documentation follow-ups

From the quick-start writer (d1 to d7; d4 and d6 are Issues 49 and 55) and verification (V-12, V-18, V-19).

42. [d1] Version strings: `docs/loaf/quick-start.md` downloads with `VERSION=0.19.0` (lines 50, 119, 180, 334, 361,
    385), which fails until v0.19.0 is published, and no release step updates the versions in the guides
    (`docs/loaf/releases.md` still names v0.18.0). Add the step to *Quick release*, and a documentation test that each
    `VERSION=` of the guides equals the package version.
43. [d2] `docs/loaf/debian.md:32` says the packaged settings select the CUDA 12 Ollama build; the default is `cuda13`
    (`config.py:556`, `config/luntu.ini:28`). Correct it and the driver sentences that follow; `test_documentation`
    passes.
44. [d3] `docs/luntu/research.md:793` says `[online] enabled` ships `false`; it ships `true` (`config/luntu.ini:89`,
    `config.py:596`). Correct it; `test_documentation` passes.
45. [d5] The README's "Stats" line (`README.md:25`, "19k lines of docs") was not updated with this cycle's guides.
    Recount in the release step of item 42, or generate it with a script.
46. [d7] Not checked on a live host: Luntu's first-run flow of the quick start, and the Debian 13 `apt install` of the
    `docker.io` dependencies. Run both on native Debian 13 (or the power-loss VM) and record them in the verification
    record.
47. [V-12] Upgrade guide: "Export before you upgrade" and the way back appear only under "Upgrade to v0.17"
    (`docs/loaf/upgrade.md:52-56`); "Upgrade to v0.18" (lines 25-38) and the channel sections (249-278) have neither,
    though v0.18.0 changed every image and ClickHouse's schema setup. Add a first `loaf export backup` with the old
    release and a rollback paragraph (reinstall, `loaf import --replace`, what cannot go back), and extend the PKG-5
    test (`test_requirements.py:186`) to require the export step in each channel section.
48. [V-18] `docs/records/verification.md` has 1027 lines, above the limit of 1000 (`development.md:101`): move the
    oldest entries whole into `yyyymmdd-verification.md` in `docs/records/archive.tar.gz`. Check: `wc -l` gives at most
    1000 and `test_documentation` passes.
49. [V-19] The v0.18.0 release notes (`docs/records/releases.md:5-6`) offer TRL per step, while LTS-9 says its image is
    not built (`luntu/lotse.py:327`): add "TRL is shown, not yet built".

Author decisions of 2027-01-02 on the issues:

50. Image replacement on import (Issue 35): `loaf import` and Luntu's import dialog ask for confirmation whenever the
    import would replace an image, and name the images; `--yes` confirms on the command line. Test: an import with an
    image type stops at the confirmation without `--yes`, and Docker state is unchanged.
51. Release gate (Issue 39): a release needs all test parts to pass. `scripts/release.py` refuses the tag unless the
    evidence of the released tree covers every part with no failure (M-9 of the maintainability proposal); reword
    `testing.md` ("Check a release candidate") and `docs/loaf/releases.md` to match. Covers items 5, 23 and 24.
52. Knowledge base first (Issue 46): document search (KNW-1 to KNW-5, RUI-30 to RUI-32,
    [knowledge base proposal](../proposals/knowledge-base.md)) goes ahead of further training features; reorder the
    milestones in `docs/proposals/next-milestone.md` so that it comes before K1.

## Future functionality

- [M-24] [An inference seam beside
  Ollama](../proposals/maintainability-and-resilience.md#m-24-an-inference-seam-beside-ollama-later): after K1 and the
  knowledge base, an optional OpenAI-compatible connection in Open WebUI to a second local server (llama.cpp or vLLM)
  with its own image pin and test; the Ollama path stays as RUI-6 says. An author decision (architecture).

[Development record](../records/development.md)
