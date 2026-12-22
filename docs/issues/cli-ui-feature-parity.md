# CLI and Luntu UI feature parity

[Project overview](../../README.md) · [Issues](issues.md) · [Resolutions](resolutions.md)

State recorded: 2026-12-22 04:15 CET.

## Verdict

Complete at capability level for the shared control-center and research-release workflows. The
previous CLI-only gaps now have Luntu controls or typed guard commands, and the Luntu-only
workspace operations are callable from the host CLI through the signed `loaf research api`
command with the selected account's permissions. The remaining CLI-only operations are host
installation/maintenance tasks and file-level transfer/config options; they are listed as
intentional host boundaries below.

## Verification performed

- Working-tree targeted suites (`tests.test_luntu_backend`, `tests.test_luntu_runner`,
  `tests.test_commands`, `tests.test_guard`, `tests.test_research`,
  `tests.test_documentation`, `tests.test_completion`, `tests.test_swift_export`): 402 tests,
  5 skipped, 2 pre-existing failures caused by the unrelated working-tree
  `config/models.ini` entry adding `qwen2.5-3b-instruct` (`test_commands` restore preview
  and `test_guard` missing defaults).
- Temporary copy with the shipped `config/models.ini` (excluding build/dist/egg-info):
  full fast discovery 1289 tests, 88 skipped, OK — no failures or errors.
- `tests.test_commands.test_parity_commands_call_the_cli_helpers_and_record_cpu` and the
  guard-path check confirm that `with_apt_repos` reaches `compose.build_apt_sources`,
  `cli.build_command`, and the Compose build variables (`LOAF_TERMINAL_BUILD_APT_SOURCE`,
  format, hash and keep-defaults) for `image.build`, `images.build` and `images.upgrade`.
- UI: `svelte-check` (0 errors, 2 pre-existing warnings) and the Vite production build
  passed in a disposable copy; Playwright layout checks at 1280 px and 780 px found no page
  overflow or console errors on the new views; the checked-in `parity_controls` browser
  step passed all 17 assertions against the mock; screenshots and mock fixtures exercised
  the new workflows.
- `research api` transport was exercised end-to-end against a disposable local HTTP
  server and via the embedded helper script for GET, JSON POST and multipart fields/files;
  multipart field names are limited to safe identifiers, and model import/export paths
  (including embedded NUL and symlink escapes) are confined to the project folder.
  `research api --file`/`--field` intentionally accepts host-readable files as the invoking
  host user; the dry run reports `account_resolved: false` because it does not open Docker.
- No default namespace changes and no GPU models were used.

## Operations with parity

| CLI capability | Luntu UI equivalent | Status |
| --- | --- | --- |
| `run` / `restart` / `stop` services, named services, all services, online/offline | System → Overview: Start/Stop/Recreate, Start all/Stop all, Online/Offline | Pass; stop now removes containers like CLI, cleanup action removes stopped Compose service containers and unused Compose networks (active/worker jobs, terminal chats/files and reserved networks stay) |
| `--cpu` serving toggle | System → Overview: Serving device GPU/CPU | Pass via typed `serving.cpu`; config-forced CPU disables GPU with a note |
| `config list/set/apply` | System → Configuration: edit, Save for later, Save and apply | Core settings pass; `ui-2-cli`/`cli-2-ui` file sync remains a host-only boundary |
| `secrets` list/show/renew | System → Secrets: list, show/copy, Renew | Core behavior pass |
| `model download/rename/rm`, default-model restore and local `model import`/`export` | System → Models: Download, Rename, Delete, Restore defaults, Local model file or folder | Pass; local paths are confined to the project folder and destinations must be new/empty |
| `export` / `import` create, restore, delete, Info/Inspect and Verify | System → Exports: New export, Restore, Delete, Info/Inspect, Verify | Pass for listed exports; host-only flags (`--sha256`, stdin, `--with-project`, `--delete` mirror) remain host boundaries |
| `research export` options | Training Release and Publish to Chat checkpoint forms: quantization + optional MS-SWIFT template; direct research-model export: quantization only | Pass; backend rejects a template for direct research-model conversion |
| `research keep` | Publish to Chat: Keep version inline action (`model.keep`) | Pass |
| `research measure` | Publish to Chat: Measure dialog (`model.measure`); latest result shown on the model row | Pass |
| `research ui-account` create/reset/delete | Account panel | Covered; UI has additional account actions not in CLI |
| Images build/rebuild/upgrade/delete/pin/clean, APT sources, no-cache and per-image upgrade | System → Images: Build/Rebuild, Upgrade per row, Upgrade all, No cache, Use configured APT sources (Open Terminal), Version, Delete, leftovers | Pass |
| Volume inspection/deletion | System → Volumes | Pass for volumes only |

## Resolved CLI-only gaps

1. **Keep/measure:** `model.keep` and `model.measure` guard commands are wired into Publish to
   Chat with inline/modal validation and measurement display.
2. **Export options:** Luntu accepts and records `quantization` and (for checkpoint exports)
   `template`; `/api/export/options` exposes the choices; direct research-model export rejects a
   template instead of silently ignoring it.
3. **Local model import/export:** `model.import` and `model.export` guard commands back the
   compact System → Models card with project-contained paths.
4. **Inspection/verification:** Exports Info now refreshes through `system.inspectBackup()` with
   loading/fallback and offers `backup.verify` (Close, Verify, Restore order preserved).
5. **Image builds:** `with_apt_repos` and `no_cache` flags reach per-image and all-image
   build/upgrade commands; per-image Upgrade is exposed.
6. **Stop/cleanup:** Overview/start-stop commands remove containers like CLI `loaf stop`;
   `resources.clean` removes stopped Compose service containers and unused Compose networks while keeping
   running/worker/terminal containers and reserved networks.
7. **CPU serving:** Overview Serving device card calls `serving.cpu`, persisting the fact and
   recreating running chat services.
8. **Host-only operations:** `loaf docker ps`/`rm` raw inspection, file-level config sync
   (`config ui-2-cli`/`cli-2-ui`), `loaf clean`, `loaf setup`/`install`, `loaf package`,
   `loaf version`, `loaf docs`, `loaf completion`, `loaf test` and `loaf integration` remain
   intended host/tooling commands, not browser control-center actions.

## Resolved Luntu-only gaps

The CLI now has `loaf research api METHOD PATH [JSON]` (with `--account`, `--field`,
`--file` and `--dry-run`). It signs the gate-compatible account headers and issues the account's
actor token on the host, then sends one read-only/isolated helper-container request to Luntu's
internal backend network. Every `/api/` route of the workspace API is reachable with the selected
account's permissions, including projects, datasets, source preparation, generation, runs,
checkpoints, evaluations, presets, downloads, promotion and exports. The existing release
commands remain `research list`, `export`, `measure`, `keep` and `ui-account`. Training
exports are private to their owning research account (`r.all` sees them read-only; an
administrator can manage them), while direct research-model exports are shared release
artifacts for accounts with `r.publish`/`r.run`. Luntu's export check, export start/repeat
paths, the guard commands and the worker's `register.py` all refuse another account's export
unless the job carries administrator context; the runner accepts an `admin` claim only from a
caller with `x.users` and receives it only for an actual cross-account administrator
replacement.

## Follow-up / boundary

The behavior boundary above is recorded here rather than edited into
`docs/specification/requirements.md`, which needs the author's approval. No significant Luntu UI
redesign was needed; all changes are incremental controls on existing pages, so no
`luntu-changes.md` proposal was required.
