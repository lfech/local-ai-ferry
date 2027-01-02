# Problems to resolve

### Problems to resolve (do not remove header)

### Issue 35: An untrusted export is host root (2027-01-02)

- Facts (auditor, A-5, read from code): the allowed import tags include `loaf/luntu:<namespace>`, the image that runs
  the three Docker socket proxies; `source` replaces the checkout's code (`stage_checkout`, `publish_checkout`);
  `installers` are recorded as trusted with the archive's own hashes and `unrecorded` list (`record_installers`,
  `transfer.py:3922`, fed at `:4209`), so `loaf setup` installs them without `--accept-cache`; `config/settings.ini`
  sets image references, `[luntu] sources_dir` and `[transfer] backup_dir` for the next `loaf run luntu`. Threat
  model T12 rates a changed export as "replaces data", and nothing in the import asks for the SHA-256 that it names.
- Options: (a) signed exports: a per-host signing key whose public key the destination records beforehand, a
  signature over `loaf.json`, and `images`, `source`, `installers` and `config` refused or confirmed explicitly when
  unsigned; (b) at least a confirmation in `loaf import` and Luntu's dialog that names these four types as "runs code
  from the export", shows the host-path and image settings that change, and asks for `--sha256`.
- Recommendation (auditor): (a) or at least (b); in either case rate T12 as Critical and say "code execution as root"
  for these types. Test for (b): an import of these types without `--sha256` and `--yes` stops at a confirmation
  naming them, and `record_installers` does not take the archive's own list as trust.
- Waits: a todo item for the chosen mechanism; relates to items 33 and 35 and to item 39 (A-2).
- Author decision 2027-01-02: `loaf import` and Luntu's import dialog ask for confirmation whenever the import would
  replace any image. Todo item 40. Signed exports and the other types (`source`, `installers`, `config`) are not
  decided.

### Issue 36: Encrypt exports by default, or ask (2027-01-02)

- Facts (outside code review of v0.18.0, checked; todo item 33): `[transfer] encrypt_exports` is off; a plain export
  can hold chats, the password hashes of Open WebUI's accounts (in its database, part of `chats`), datasets and
  terminals; the Luntu accounts' hashes are in `secrets`, which only an encrypted export holds (CFG-5, BAK-4).
- Options: (a) encrypt by default; (b) keep plain by default, and ask in `loaf export` and Luntu's dialog when a
  plain export holds such parts.
- Recommendation: the review names both options and leaves the choice to the author.
- Waits: todo item 33.
- Author decision 2027-01-02: encrypt exports by default (option a) on hosts whose secrets are
  encrypted (`loaf secrets encrypt`); hosts with plain secrets keep plain exports by default. Todo item 33.

### Issue 37: Lifetime of an actor token at the runner (2027-01-02)

- Facts (auditor, A-6, low): the gate mints a token per request (`gate.py:560-598`) and the guard checks `blocked` and
  the permissions on every call (`guard.py:305-338`), while the runner accepts the token's own permission list and
  checks neither `blocked` nor the revision (`runner_api.py:118-123`, `acts_for` `:35-38`);
  `actor.ACTOR_TTL_SECONDS = 15 * 60`. A compromised Luntu web app can replay a token for up to 15 minutes after an
  administrator blocked the account or removed `r.run` or `r.all.write`, and start or cancel GPU jobs (RUI-8, RUI-10,
  CTL-10, T9; QA P0-10).
- Options: (a) shorten the TTL to what a per-request token needs (for example 60 s plus the 30 s skew), after
  checking that no Luntu background path reuses a token; (b) the runner asks the guard for `blocked` and the revision
  on job start and cancel.
- Recommendation (auditor): either; the TTL trades off against long Luntu operations, so the authors or the security
  specialist decide. Test: a token issued 120 s ago is refused, or a blocked account's token gets 403.
- Waits: a todo item for the chosen option.

### Issue 38: Where the MS-SWIFT argument classification lives (2027-01-02)

- Facts (outside code review, checked; todo item 45): the runner takes the accepted arguments from the worker image's
  schema and `jobs.py` refuses by a list (`REFUSED`, `REFUSED_PREFIXES`), so an argument of a newer MS-SWIFT or
  transformers is accepted unreviewed; the classified fixture of `SchemaClassificationTests` guards this only in the
  tests, and RUI-12 names the test fixture as the classification's place.
- Options: (a) ship the reviewed classification in the package, accept only `safe`, `path` and `restricted`
  arguments, and reword RUI-12; (b) keep the fixture as the place and only make its image check run.
- Recommendation (outside review): (a), with the image check on the kept MS-SWIFT worker of the Test images step.
- Waits: todo item 45 (the RUI-12 wording is a specification change).

### Issue 39: Release evidence bound to the released tree (2027-01-02)

- Facts: `loaf test` records no commit or tree and `scripts/release.py:39-101` checks the version and tag only; the
  v0.18.0 badge run failed and its table and badges were edited by hand after partial reruns (senior system
  engineer, M-9; verification, V-9, `docs/records/testing.md:12-15`); v0.18.0 ran `browser` and `power-loss` small
  (V-8, todo item 22); todo item 26 adds the installed wheel, executable and Debian package of the draft to the release
  check, which extends `testing.md`'s "Check a release candidate".
- Options: (a) M-9: `loaf test --badges` writes `data/tests/evidence.json` (commit, clean tree, tree hash, parts and
  profiles, counts, failed and skipped names, artifact digests), and `release.py` refuses a tag unless evidence of
  HEAD's tree covers `baseline`, `extended`, `docker`, `network`, `cpu`, `gpu`, `browser --full` and
  `power-loss --full` with no failure and no skip; a rerun of the failures on the same tree may complete it; the test
  record is generated from the evidence. (b) V-9's alternatives: always a new complete badge run, or
  `loaf test failed --badges` merges a rerun into the last entry with a mark.
- Recommendation (senior system engineer): (a), with the wording in `testing.md` ("Check a release candidate") and
  `docs/loaf/releases.md` ("Quick release"); verification leaves the merge rule to the author.
- Waits: todo items 22, 26 and 44; M-9 (no todo item until approved).
- Author decision 2027-01-02: a release needs all test parts to pass. Todo item 21.

### Issue 40: Test the default `cuda-slim` training worker (2027-01-02)

- Facts (senior system engineer, M-10): the default `swift_mode` is `cuda-slim` (`config.py:565`), the test images
  build only `cpu` and `cuda` (`tests/test_docker_swift.py:160-161`); the v0.16.0 offline training fault lay in the
  default worker. Test-images decision 1 keeps the `cpu` and `cuda` workers between runs.
- Options: test `cuda-slim` beside `cpu` and `cuda` (about 9 GB more kept), or instead of `cuda`.
- Recommendation (senior system engineer): a check that fails when a shipped default has no test image, and the
  offline training test on the `cuda-slim` image under the GPU lock; until decided, M-9's evidence lists the gap.
- Waits: M-10 (no todo item until approved).

### Issue 41: Rule "every fix names its regression test" (2027-01-02)

- Facts (senior system engineer, M-11): the development record names regression tests only in places; QA P1-07 asks
  that a regression test fail on the faulty code.
- Options: add to `development.md` "every fix names its regression test, which fails on the faulty code", or keep
  only the documentation check of todo item 5.
- Recommendation (senior system engineer): add the wording; the check (item 5) goes ahead without it.
- Waits: the `development.md` part of todo item 5.

### Issue 42: Read the previous archive format before v1.0 (2027-01-02)

- Facts (senior system engineer, M-16): formats 2, 3, 4, 5 and 7 came in five weeks and each release reads only its
  own (`ARCHIVE_VERSION_MIN = ARCHIVE_VERSION = 7`, `config.py:32-35`); GEN-4 and `development.md` prohibit backward
  compatibility before v1.0.0; the launcher carried in each export folder keeps old exports importable.
- Options: keep GEN-4 for archives, or allow one exception: each release also imports format N-1 through one
  conversion function, tested by the golden archives (todo item 42).
- Recommendation (senior system engineer): the N-1 exception; the work of items 28, 41 and 42 goes on without it.
- Waits: M-16 (no todo item until approved).
- Author decision 2027-01-02: no. GEN-4 stays for archives; each release reads only its own format.

### Issue 43: Safety export before a one-way upstream migration (2027-01-02)

- Facts (senior system engineer, M-18): Open WebUI and ClickHouse convert their data at the first start of a new
  version and cannot go back (upgrade to v0.17); verification V-12 (todo item 3) adds the manual export step to the
  upgrade guide.
- Options: when Luntu's *Adopt and rebuild* or `loaf build` adopts a new pin of such an image, first write an export
  of `chats` and `telemetry` with the current launcher and stop the adoption if it fails; or leave it to the guide.
- Recommendation (senior system engineer): the automatic export; it costs the size of the chat database per
  adoption and adds behaviour to the approved pin adoption (`docs/proposals/done/image-pin-upgrade.md`).
- Waits: M-18 (no todo item until approved).

### Issue 44: Model integrity: `loaf status` or `loaf models verify` (2027-01-02)

- Facts (todo item 2; senior system engineer, M-22): `loaf status` passes with a damaged model by design, since it
  checks images, volumes and ports (STS-1), and `release_handoff.py` expects exactly that; a model damaged before the
  export is not noticed on import until item 32's hash check lands.
- Options: (a) `loaf status` checks model content; (b) `loaf models verify [NAME]` and a button on Luntu's Models page
  stream every blob through item 32's hasher in a network-less helper and name damaged models with the way to replace
  them, with a new requirement beside STS-1; (c) neither.
- Recommendation (senior system engineer): (b); it answers the review without making status slow.
- Waits: M-22 (no todo item until approved); item 32.

### Issue 45: Human review of the critical paths (2027-01-02)

- Facts (outside review, todo item 35; senior system engineer, M-8): no record says which of the Docker proxies, the
  command guard, the import code, the locks, the secrets and Luntu's gate a person has reviewed; the auditor's
  A-2, A-3 and A-5 lie in the import code.
- Options: who does the line-by-line review, and whether the release notes state the reviewed share of the critical
  paths from the register `docs/records/review.md`.
- Recommendation (senior system engineer): the register with reviewer, date and file hash, and a documentation test
  that warns (does not fail) when a reviewed file changed; the review itself is the author's.
- Waits: todo item 35.

### Issue 46: Document search before further training features (2027-01-02)

- Facts (outside review, todo item 35): the review recommends document search (KNW-1 to KNW-5, RUI-30 to RUI-32) ahead
  of further training features; `next-milestone.md` places K2 after K1; the senior system engineer (M-24) also rates
  document search higher for the inference score than a second server; todo v0.19.0's done item *Training promise in the
  guide* records that training teaches little fact content.
- Options: document search next, or K1 first as planned.
- Recommendation (outside review): document search first.
- Waits: todo item 35; the order of the roadmap after v0.19.0.
- Author decision 2027-01-02: yes, the knowledge base (document search, KNW-1 to KNW-5, RUI-30 to RUI-32) goes ahead
  of further training features. Todo item 1.

### Issue 47: v0.18.0 release note on the v0.17.0 bug (2027-01-02)

- Facts (check of todo item 2): the v0.18.0 release notes and commit af3c228 say "an evaluation did not start because
  its model name was refused", while the bug lay in `export.py` and `promote.py`, which refused base models below
  `/models/hub` (development record 2026-12-29 03:10); `evaluate.py` accepted them already.
- Options: correct the note in `docs/records/releases.md` (and on the published release), or leave the published
  text.
- Recommendation: none recorded; the check of item 2 found the mismatch and leaves the wording to the author.
- Waits: todo item 2.

### Issue 48: Requirement checkboxes and the legend (2027-01-02)

- Facts (verification, V-1 and V-20): LTS-1 to 3 (`test_lotse.py`) and LTS-4, 7 and 8 (`test_luntu_lotse.py`, 42
  tests), and LTS-5 are implemented and tested but `[ ]`, since the F5 tick of the Lotse merge was not done
  (`docs/records/development.md:251`); BAK-1, 3, 5 to 7, RST-1, 4, 6, CFG-7 and SRV-2 have code and tests and no
  named open part; CTL-1 to CTL-14 are `[ ]` without a reason; REL-1 is a procedure "not enforced by code", so under
  the legend it can never be `[x]`. OLL-4 (ROCm never run on AMD hardware), SET-3 (simulated commands only) and GEN-1
  (native Debian 12 and 13; every recorded environment is WSL2) are `[x]` without real-host evidence.
- Options: tick LTS-1 to 5, 7 and 8 with their test ids and name the open part of each other `[ ]` id (todo item 18
  proposes them); give procedures like REL-1 a legend of their own; add a state "met in code, not yet shown on target
  hardware", or run SET-3 in Debian 12 and 13 VMs and record native runs.
- Recommendation (verification): the traceability pass with each change to the author; a separate legend state for
  procedures and for "not shown on target hardware".
- Waits: todo item 18.

### Issue 49: Specification text corrections (2027-01-02)

Corrections that change `docs/specification`; each needs the author's approval:

- NET-1 and SYS-6 (verification, V-2): "only Open WebUI is published" is false; the Luntu gate is published on 3002
  (`compose.yml:827-830`) and OpenLIT on 3001 when insight is on. Proposed: "Open WebUI and the Luntu gate are
  published on loopback, and OpenLIT too when insight is on". The test is todo item 6.
- RES-2 (verification, V-5): "the CLI keeps only `loaf research measure`", while the CLI has nine research commands.
  Proposed: "the only evaluation command of the CLI is `research measure`".
- `testing.md` (verification, V-17): "Browser workflow check" and the coverage table say training runs in the
  MS-SWIFT web UI, but it runs in Luntu (`test_browser_workflow.py:3`); the part table says `docker` needs "no
  internet", while "Test images" says a cold cache needs it; the "Configuration" and "Deployment" rows promise "local
  overrides" and "single-line edits" without naming CFG-1.
- `testing.md` (verification, V-7): name the Luntu frontend part of todo item 24.
- LCH-1 (verification, V-21): "group `docker`, mode 0660" holds only in the system deployment; a project lock is
  0600 (`locks.py:45-50`). Proposed: "0660 with group `docker` in the system deployment, owner-only in a project".
- `testing.md:249` (quick-start writer, d4) links `README.md#quick-setup`; better `docs/loaf/quick-start.md`.
  `docs/loaf/launcher.md:9` has the same link and, as a guide, needs no approval.
- Recommendation (verification; quick-start writer for d4): the wording proposed above; `test_documentation` passes.
- Waits: todo items 6 and 24.

### Issue 50: MOD-5 and EXP-5 on stopping chat serving (2027-01-02)

- Facts (verification, V-3): MOD-5 says `loaf model import` stops chat serving "as `research export` does"; EXP-5 says
  `research export` registers through Ollama's HTTP API "with no stop or restart"; `cli-help.md` documents today's
  stop and restart.
- Options: MOD-5 states its own stop and restart without pointing to `research export`; or `model import` moves to
  the HTTP API path too.
- Recommendation (verification): one of the two, so that the specification reads consistently; after EXP-5 a test
  shows that `research export` does not call `compose stop`.
- Waits: MOD-5 and EXP-5 work (no todo item yet).

### Issue 51: Where generated lock files belong (2027-01-02)

- Facts (verification, V-4): GEN-6 `[x]` keeps the online-resolved locks in the settings folder (part of the `config`
  type); CFG-9 `[ ]` says everything loaf generates goes into the deployment's data folder; the checkout holds an
  untracked `config/datajuicer.lock`.
- Options: the locks move to `data/` and the `config` type takes them from there; or CFG-9 names the settings-folder
  locks as an exception.
- Recommendation (verification): decide which requirement wins; the `.gitignore` rule (todo item 7) goes ahead.
- Waits: todo item 7.

### Issue 52: Security behaviour without a requirement (2027-01-02)

- Facts (verification, V-6): `loaf secrets encrypt`, `derive` and `renew` (`vault.py`) encrypt the secrets with a
  Luntu password or derive the export password from it, with no requirement id; `loaf research api METHOD PATH`
  (`cli.py:3819`, `luntu_api.py:3-24`) signs the gate's account headers and acts as any Luntu account, by default the
  first administrator, and adds no Activity entry, against CTL-12 and RUI-8; `[package] code_signature_fail_allow`
  (`config.py:707`, `signing.py:199`) turns PKG-3's refusal into a warning; `loaf inspect`, `loaf activity`,
  `loaf config export|import`, `research jobs|wait|cancel` and `loaf package reset` are also unlisted (QA P0-12,
  P0-14).
- Options: write requirements for the vault and key derivation, for `research api` (attribution to the host user in
  Activity, its permission model) and for the fail-allow switch, then test each; or remove a path.
- Recommendation (verification): the requirements; a backend test shows a `research api` change in Activity with the
  host user.
- Waits: a todo item after the requirements.

### Issue 53: VER-3's 0.5 s limit (2027-01-02)

- Facts (verification, V-13): `testgroups.py:33-37` sets `BASELINE_LIMIT = 0.5` and notes only above
  `DRIFT_ABOVE = 1.0` s, as `testing.md` says; VER-3 `[x]` says a baseline test "takes at most 0.5 s". No test is in
  that range today.
- Options: note above 0.5 s and keep the hysteresis only for moving tests back; or reword VER-3 as a target with a
  1 s tolerance.
- Recommendation (verification): either, tested by a `test_testing_runner` case with a 0.7 s sample.
- Waits: a todo item after the choice.

### Issue 54: `build` and `import` with an unreadable settings database (2027-01-02)

- Facts (verification, V-22): `cli.py:2907-2927` lets `build`, `import`, `docker`, `status`, `test` and others warn
  and use the shipped defaults when the settings database exists but cannot be read; `build` then builds the shipped
  versions against the stored pins (IMG-4), and `import` changes volumes with `backup_dir`, the service switches and
  `archive_version_min` from the defaults. Only `cli-help.md` documents it.
- Options: specify the degraded mode: `build` without `luntu` refuses unless `--use-defaults` is given, and `import`
  uses defaults only for the parts that do not depend on settings, or only when the archive carries `config`; or
  document today's behaviour as a requirement.
- Recommendation (verification): the stricter mode, with unit tests of `read_settings` with an unreadable database
  for both commands.
- Waits: a todo item after the choice.

### Issue 55: A proposal in `done/` that still waits for a decision (2027-01-02)

- Facts (quick-start writer, d6): `docs/proposals/done/open-webui-agent-settings.md:3` says "Status: proposed, pending
  author decision", while it is in `done/` and listed in the README's guide table (`README.md:256`).
- Options: decide it and update the status; or move it back to `docs/proposals/` and its README row.
- Recommendation: the author says where it belongs; the writer then moves it and keeps the links working.
- Waits: no todo item.
- Done 2027-01-02 (senior system engineer decision): moved back to `docs/proposals/`, since none of its `[webui]`
  keys exist in the code or `luntu.ini`; it stays open for the author's decision on its content.

### Deferred items

### Static analysis warnings

### Complexity audit
