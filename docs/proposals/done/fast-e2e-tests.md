# Fast end-to-end tests: power loss and browser workflow

[Project overview](../../../README.md) · [Test selection](test-selection.md) · [Verification guide](../../specification/testing.md) ·
[What a failure leaves](../../loaf/transfer.md#what-a-failure-leaves) · [Quality assurance P0-03](../../records/quality-assurance.md)

2027-01-01 · **System engineer decision, approved by the author on 2027-01-01** ("Blanko approval for fast test proposal
hereby given"), which covers the `testing.md` wording of [step 9](#developer-steps). The questions below take the system
engineer's defaults: `--full`, small by default for both parts; the release check uses `--full`; the cached model files
and the power-loss base image stay between runs until `loaf clean`; the reset from inside the machine counts as a power
loss for the small profile; `testing.md` gets its power-loss section. Implemented on 2027-01-01; the
[measured runtimes](#measured-runtimes) replace the estimates, and the deviations are listed there.

## The author's order

"Lets make the browser and power loss tests faster. Ask the system engineer whether there is something to optimize.
E.g. do we need such big exports or can we run the power loss tests with some size configuration or predefined profiles
with the default being a small export in power loss, that takes only max ~ 5 min each."

## Answer in short

- **The export is not big, and its size is not where the time goes.** Each transfer moves 96 MiB (two volumes, 12 files
  of 4 MiB per folder) and takes 10–13 s. A reset costs 85–88 s: two boots of the machine, Docker's start, the check and a
  second transfer. The 38 and 48 min of 30 December came from the emulated processor and a 30 s wait at every boot; with
  `/dev/kvm` and `noresume` (in the tree since 1 January, not yet measured as a test) one task takes about
  76 s + 8 × 87 s ≈ 13 min, import and export side by side.
- **Cut at the right moments instead of at many moments.** The import and the export go through named on-disk states
  (`S.part`, `S`, `S.done`, `S.add`, `S.added`, the note, `.loaf-backup-*`, the final folder name). A small guest
  watcher cuts the power right after each state appears. That covers every phase by construction, on any host speed,
  with fewer resets; the resets can then run in parallel from one preparation.
- **Two profiles**, `small` by default and `full` for a release, selected by `loaf test … --full` and written into the
  test record. Small: 4–5 min for both power-loss tests together, about 11 min for the browser workflow.

## What each test must prove

| Test | Requirement it verifies | Smallest case that still proves it |
| --- | --- | --- |
| `test_an_import_leaves_the_old_or_the_new_files` | [What a failure leaves](../../loaf/transfer.md#what-a-failure-leaves), rows *Import with `--replace`* and *new volumes*; RST-3 (each model or dataset as a whole); P0-03/P0-04 | one volume on the *add* path (`models-research`: `S.add` → `S.added`) and one on the *replace* path (`datasets-own`: `S.part` → `S` → `S.done`); at least 3 files per folder so that a cut in the unpack leaves some whole, one torn, some absent; a cut after every state change; the next import must work |
| `test_a_finished_export_is_complete` | same table, row *Export, any phase*; BAK-1 (a folder per *successful* run), BAK-2 | a cut while the archive is written, after the launcher is flushed, right after the folder gets its final name, and right after the command returned; every folder with a final name verifies; the volume is unchanged; the next export works |
| `test_1_deployment_starts` | IMG-1, SRV-2 (`run online`, `run chat`), RES-1 | one start of a deployment with Luntu and chat |
| `test_2_chat_uses_terminal_and_web_search` | WUI-1 (first sign-up), TRM-1, WEB-1 | one chat, one terminal call, one web search |
| `test_3_trained_model_answers_in_open_webui` | RUI-14, RUI-17, EXP-1, EXP-5, WUI-3/REL-1 (grant) | one training in the browser, one export, one answer, one grant |
| `test_4_update_replaces_the_model_beside_a_kept_version` | EXP-5, EXP-9 | a second, distinguishable model; the grant survives |
| `test_5_replaced_gguf_is_deleted_and_other_models_are_refused` | EXP-5 | one re-export and two refusals |
| `test_6_removed_version_stays_away_after_a_restart` | MOD-8, SRV-2 (`run last`) | one stop and start |

**Sizes that matter.** The state machine, not the volume of data, decides correctness. What a size must still cross:
a file larger than loaf's read chunk (16 KiB), Python's copy buffer (64 KiB), a tar record (10 KiB) and many pages, so a
file can be torn inside: 1–4 MiB. What the size used to buy, a mixture of persisted and lost pages at the cut, comes from
the kernel's writeback, which starts only above about 10 % of the guest's 900 MB or after 30 s. The small profile sets
`vm.dirty_expire_centisecs=100`, `vm.dirty_writeback_centisecs=50` and `vm.dirty_background_bytes=1048576` in the guest
([kernel `vm` sysctls](https://docs.kernel.org/admin-guide/sysctl/vm.html)), so 14 MiB reach the disk in the same
piecemeal way that gigabytes do on a default host. The full profile keeps the kernel's defaults and today's 96 MiB.

## Power loss: design

**Event cuts.** The guest gets `inotify-tools`. A watcher started by `guest.py` beside the task follows the project's
data folder and the two volumes below `/var/lib/docker/volumes`, and at the chosen event writes `b` to
`/proc/sysrq-trigger`: an immediate reset without a sync, which QEMU (`-no-reboot`) ends like the pulled plug of
`vm.py`. The cut lands within a millisecond of the event, before the following `sync` of the helper scripts. Events:

| Import | Export |
| --- | --- |
| I1 the note appears · I2 `S.part` created (set-aside under way) · I3 `S` renamed (set aside, not yet synced) · I4 half of the new files closed in `S.add` · I5 `S.added` · I6 `S.done` (committed) · I7 note rewritten `complete` · I8 first removal in `S.done` · I9 note removed | E1 `.loaf-backup-*` created · E2 archive at half its final size · E3 launcher closed · E4 the final folder name appears · E5 the command returned (`POWER-LOSS end 0`) |

The uncut timing run that `vm.py` already makes records the event trace. A trial names its event; a named event that
the timing run did not see fails the test, so a renamed state in `transfer.py` cannot silently drop a phase. This is
ALICE's and CrashMonkey's point, taken to the level of this harness: crash-consistency bugs sit at persistence points
(fsync, rename), and most reproduce with very small workloads
([Pillai et al., OSDI 2014](https://www.usenix.org/conference/osdi14/technical-sessions/presentation/pillai);
[Mohan et al., OSDI 2018](https://www.usenix.org/conference/osdi18/presentation/mohan)).

**One preparation, parallel trials.** Import and export start from the same prepared disk (old volumes, archive of
the new ones), so one container prepares it once instead of twice. Each trial has its own qcow2 overlay on it, so trials
are independent, and the container runs them from one pool of 4 (`POWER_LOSS_JOBS`, memory limit 4 × 1.2 GB): 4
machines of 2 vCPUs and 900 MB fit the reference host (8 threads, 11 GiB). Each test still waits for the lines of its own
task. Event cuts do not depend on timing, so contention cannot move them; time cuts of the full profile take their
moments from a timing run under the same pool size.

**A cached base disk.** Today every run rebuilds the emulator image, because loaf's source is copied into the guest's
root before the 6 GB disk is made. The guest's system disk (Debian, Docker, kernel, helper image) becomes an image tagged
by the hash of the harness files and kept between runs; loaf's source and `guest.py` reach the machine on a second small
ext4 disk that `vm.py` makes at run time (`mke2fs -d`, a few MB), mounted read-only at `/power-loss/src`.

**Profiles** (one table in `test_power_loss.py`, passed to `vm.py` and `guest.py` as arguments):

| | `small` (default) | `full` (`--full`, release) |
| --- | --- | --- |
| data per folder | 4 files: 3 × 1 MiB, 1 × 4 MiB (14 MiB in all) | 12 × 4 MiB (96 MiB, today) |
| guest writeback | eager (above) | kernel defaults |
| cuts per task | the event cuts (import 9, export 5) | the event cuts and `POWER_LOSS_RESETS` time cuts (8) |
| trials in parallel (both tasks) | 4 | 4 |

**Recorded.** Each trial line names its cut (`ok import cut at I6 S.done … (52 s)`), the last line sums it up
(`power-loss small: import 9/9, export 5/5, 14 MiB, eager writeback, kvm`), the runner prints the profile beside every
part that has one, `--badges` writes it into the testing record (`power-loss (small)`), and the runtime measurements of a
full run are kept under `TEST_ID[full]`, so that the estimates of `--max-total-runtime` do not mix the two.

**Considered and left out.** [dm-log-writes](https://docs.kernel.org/admin-guide/device-mapper/log-writes.html) replay
(CrashMonkey) and dm-flakey would test reordered writes between flushes, which the current harness states it does not
cover (a drive that loses its own cache), but they need a device-mapper stack under Docker's data in the guest and a
replay checker: a later step for the full profile only. SQLite's simulated crashes through a test VFS
([How SQLite Is Tested](https://www.sqlite.org/testing.html)) correspond to `test_transfer_failures`, which stays the
cheap baseline beside the real resets. Restoring the first boot of every trial from a saved QEMU state is kept as
option 5 below, only if the measurement of step 1 shows that boots dominate.

## Browser workflow: design

Measured 30 December under load 18 min; alone it ran in 521–641 s (verification records). Where it goes, from the code:
a new Playwright container, a new Chromium and a full sign-in for each of about 12 browser calls, with 3.5 s of fixed
waits each; `loaf build` and `loaf download` (Qwen2.5 0.5B safetensors and Granite GGUF, about 1.2 GB) in test 1; up to
3 tries per tool call in test 2 because the small model does not always call the tool; a wait of up to 180 s for the
probe workers at the first training plan; two trainings and three exports, one after the other.

| Change | Profiles | Saves (estimate) |
| --- | --- | --- |
| One Playwright container per class (`docker run -d … sleep infinity`, steps by `docker exec`), and Open WebUI's sign-in saved once as Playwright storage state and loaded by later steps, with a fall-back to the sign-in form ([Playwright authentication](https://playwright.dev/docs/auth), [worker fixtures](https://playwright.dev/docs/test-fixtures)) | both | 8–12 s per call, about 2 min |
| Replace `wait_for_timeout` (2 s in `enter` and `models`, 1.5 s in `chat`) by waits for the element ([Playwright: never wait for a timeout](https://playwright.dev/docs/api/class-page#page-wait-for-timeout)) | both | about 40 s |
| Set `temperature 0` and a fixed `seed` for Granite in this deployment through Open WebUI's model API; keep the 3 tries | both | 0–2 min, mostly the flaky tries |
| Warm the MS-SWIFT probe in test 1 right after `run online`, while `run chat` and test 2 run | both | up to 2 min of test 3 |
| Start the second training as soon as the first one has its checkpoint, so it runs while test 3 exports, chats and grants; test 4 keeps `research keep` before the second *export*, which is what EXP-9 needs | both | about 1 min |
| Tag the images of `LOAF_TEST_TAG` for the namespace instead of `loaf build`, and import the two pinned models from a cached archive in `data/tests/cache/` (made by the first full run) instead of `loaf download` | small | 2–3 min |

The full profile builds and downloads as today. Sharing one deployment with other parts is left out: the workflow
checks a first sign-up and a restart, which need a deployment of its own.

## Estimated runtimes

Reference host with `/dev/kvm`; power-loss per test is the wait of that test, both tasks run at the same time.

| Test | 30 Dec | today's tree (est.) | small (est.) | full (est.) |
| --- | ---: | ---: | ---: | ---: |
| power loss, import | 48 min | 14 min | 4–5 min | 13 min |
| power loss, export | 38 min | 13 min | 3–4 min | 10 min |
| browser 1 deployment | 210 s | 210 s | 70 s | 190 s |
| browser 2 chat | 202 s | 202 s | 90 s | 100 s |
| browser 3 training | 228 s | 228 s | 150 s | 150 s |
| browser 4 update | 169 s | 169 s | 110 s | 110 s |
| browser 5 re-export | 88 s | 88 s | 80 s | 80 s |
| browser 6 restart | 170 s | 170 s | 140 s | 140 s |
| **browser part** | **18 min** | **18 min** | **11 min** | **13 min** |

Small power loss: cached base disk ~0 (first run 3–5 min), one preparation ~40 s, then 14 trials at ~50 s each
(two boots ~15 s each, the transfer to the event, the check with a 14 MiB transfer) in 4 rounds of the pool of 4.
Full: 30 trials at ~87 s in 8 rounds.
Without `/dev/kvm` the emulated processor takes 3–5 min a trial, and the small profile about 15 min; the runner says so.
All figures but the 30 December column are estimates until step 1 measures them.

## Measured runtimes

Reference host (WSL2, 8 threads, 11 GiB, `/dev/kvm`, RTX 4070 Ti SUPER), 2027-01-01, one run each; test time as
`loaf test` measured it.

| Part | before (today's tree) | small | full |
| --- | ---: | ---: | ---: |
| power loss, both tests (each waits for the one container) | 356 s + 175 s image build | 177 s, image cached | 382 s |
| browser workflow, six tests | 1114 s | 999 s (first run, fills the model cache), 772 s (third run) | not run |

Power loss before: 16 trials of 22–39 s (boot 4–6 s, check 14–22 s), one machine per transfer. Small: one preparation
(14 s), timing runs 5 and 8 s, 14 event trials of 18–55 s in a pool of 4; every event seen. Full: 30 trials (17
import, 13 export) of about 60 s in the same pool, 96 MiB. Boots stay below 15 s, so
step 5 (saved machine state) is left out.

Browser before, per test: 315, 160, 213, 160, 71, 185 s. Of test 1, 136 s were the build of the Playwright image and
123 s `loaf download models`; `loaf build` took 18 s. Small: test 1 191 s (cache fill 110 s, the two `loaf model
import` 23 s, image and container 1 s), tests 2–6 211, 201, 145, 71, 172 s. Third run, cache filled: 54, 141, 190,
140, 70, 168 s. The second run failed in test 6: after the restart the saved session left Open WebUI at its "500:
Internal Error" page; a step now falls back to a cleared session and the sign-in form, which the third run used. What remains is mostly not the test's: the
first answer of a new Ollama container takes 60–180 s, because llama-server compiles its GPU kernels at the first load
(89 s warm-up and 3.9 tokens/s for the first prompt, then about 1000 tokens/s), in tests 2, 3 and 6. The MS-SWIFT probe
wait before the first plan is 15 s, and every tool call succeeded at its first try.

Deviations (developer decisions): the watcher uses inotify through `ctypes` in `guest.py`, not `inotify-tools`; E3 is
"the launcher copy has its full size", because a tiny file is closed before the watch of its new folder exists; the
Playwright image is kept as `loaf-workflow-browser:HASH` like the power-loss image (the largest single saving); `loaf
build` stays in the small profile (18 s cached, tagging would test stale images); the probe warm-up, the early second
training and the deterministic Granite settings are left out, measured gains of at most 15 s, about 1 min with a race on
the exported checkpoint on an 11 GiB host, and no flaky tries.

## Developer steps

For one developer (*backend*, tests), area *CLI and deployment*, after the developer who speeds up other slow tests has
handed back (these two files are theirs until then). Acceptance test, written first: `loaf test power-loss` passes in
≤ 5 min per test on the reference host, `loaf test power-loss --full` passes, a removed event name in the profile table
fails the test, and `loaf test browser` passes 3 runs in a row.

1. **Measure first.** `vm.py` prints boot-to-Docker, transfer and check time per trial; the browser test prints the
   duration of each `loaf` command and browser step. One run of each, figures into this proposal.
2. **`--full`.** `cli.py` option for `test`; the runner sets `testgroups.FULL` in-process (no environment switch, as in
   test selection); `--dry-run` and the run summary name the profile per part; measurements of a full run under
   `TEST_ID[full]`; `--badges` writes the profile into the record entry. Unit tests in `test_testing_runner`.
3. **Power-loss profiles and disks.** `PROFILES` table in `test_power_loss.py`; `guest.py` takes files, sizes and the
   cut event as arguments; `init.sh` sets the writeback sysctls of the profile; `inotify-tools` in the guest image; the
   base disk without loaf, kept under a hash tag, and loaf's source on a second disk made by `vm.py`.
4. **Event cuts and pool.** Watcher in `guest.py` with the event table above; `vm.py` records the trace in the timing
   run, fails on a missing event, prepares once for both tasks, runs the trials of both from one pool of
   `POWER_LOSS_JOBS` (default 4) with one overlay each, and prints the summary line. `POWER_LOSS_RESETS` stays the number of time cuts of the full profile.
5. *Only if step 1 shows boots above 15 s a trial:* the first boot of a trial restores a QEMU state saved once after
   Docker started (`migrate` to a file, `-incoming`); the check boot stays a cold boot.
6. **Browser session.** One Playwright container per class, storage state in the screenshots folder, no
   `wait_for_timeout`; `workflow_browser.py` keeps one step per call.
7. **Browser workflow.** Deterministic Granite parameters; the probe warmed in test 1; the second training started in
   test 3; in the small profile image tags and the cached model archive (written by a full run, keyed by the
   revisions in `MODELS`, removed by `loaf clean`).
8. **Harness tests.** Baseline tests for the profile table, the event list against `transfer.py`'s state names, and
   the pool schedule with a fake machine.
9. **Documentation** (after the author's approval for `testing.md`): a *Power loss check* section in `testing.md`
   (what it proves, the two profiles, `/dev/kvm`), the browser section's runtime and profiles, `--full` in
   `docs/loaf/cli-help.md#test`, P0-03 in `quality-assurance.md`, and the test module docstrings.
10. **Verification.** `loaf test power-loss` three times and `--full` once, `loaf test browser` three times and `--full`
    once, in disposable namespaces; the verification record gets the measured times.

## Risks

- **Small loses** the time cuts between the named events (Docker's own metadata, the middle of a gzip member, the
  launcher copy), realistic writeback of a large working set, and the build and download paths of the browser workflow.
  The full profile keeps all of them and runs before every release; event cuts I4 and E2 still cut inside the data.
- **Eager writeback** makes more states reachable, not fewer; a bug that needs default writeback shows only in full.
- **A guest-issued reset** (`sysrq b`) drops the guest's page cache exactly like the pulled plug, but it runs inside the
  kernel that is being cut; the full profile's host-side kills remain the reference.
- **Parallel machines** need about 5 GB together; with other parts running at once (`[tests] jobs`) the pool shrinks
  to what the free memory holds, and the run takes longer; the summary line says how many ran at once.
- **Cached images and models** can hide a broken build or download in the small profile until the next full run.
- **Deterministic chat settings** could make a tool call fail every time instead of sometimes; the 3 tries stay, with a
  new seed each.

## Questions for the author

1. **Name and default.** `loaf test … --full` with `small` as default for both parts, or `--profile small|full`? (Loaf
   already uses "profile" for Compose profiles, SRV-1, hence the flag.)
2. **Release rule.** Does the release check (`testing.md`, *Check a release candidate*) require `--full` for
   `power-loss` and `browser`, while `--badges` and daily runs take small?
3. **Caches.** May the browser test keep a model archive of about 1.3 GB in `data/tests/cache/` and reuse images of
   `LOAF_TEST_TAG` between runs, and the power-loss test keep its base image (about 1.5 GB) until `loaf clean`?
4. **Guest reset.** Is a reset issued inside the guest at an event an acceptable power loss for the small profile?
5. **Specification.** `testing.md` has no power-loss section yet; approve adding one as in step 9.
