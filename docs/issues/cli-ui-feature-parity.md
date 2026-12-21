# CLI and Luntu UI feature parity

[Project overview](../../README.md) · [Issues](issues.md) · [Resolutions](resolutions.md)

State recorded: 2026-12-21 22:56 CET.

## Verdict

Not complete. The CLI and Luntu UI are not completely alternative workflows for
running loaf. Core control-center operations are largely mirrored, but there
are gaps in both directions and several behavioral differences.

## Verification performed

- Inventoried the 24 CLI commands, the 27 typed command-guard commands, the
  Luntu API routes and the Svelte UI actions.
- Ran `tests.test_commands`, `tests.test_guard`, `tests.test_luntu_backend`,
  `tests.test_luntu_gate`, `tests.test_backups`, `tests.test_transfer`,
  `tests.test_config`, `tests.test_research`, `tests.test_training`,
  `tests.test_documentation`, `tests.test_requirements`,
  `tests.test_launcher`, `tests.test_luntu_runner` and
  `tests.test_luntu_autobatch`: 710 tests OK, 5 skipped.
- Re-ran `tests.test_commands`, `tests.test_guard`,
  `tests.test_luntu_backend`, `tests.test_backups` and `tests.test_config`
  after the latest working-tree edits: 295 tests OK.
- Full fast discovery: 1249 tests, 88 skipped, 3 environment-only errors in
  `test_package.PackageTests` (missing editable-install metadata and license
  files in the runtime `.venv`); no parity failure.
- Read-only CLI checks against the existing export passed:
  `loaf inspect exports/20261221-1339_local-ai-ferry` and
  `loaf --project-dir /prj/local-ai-ferry --namespace= export --verify
  --archive exports/20261221-1339_local-ai-ferry`.
- Browser UI tests were not run: `node_modules`/Svelte tooling and Playwright
  are absent in this checkout. UI coverage was checked statically and through
  backend/guard tests.

## Operations with parity

| CLI capability | Luntu UI equivalent | Status |
| --- | --- | --- |
| `run` / `restart` / `stop` services, named services, all services, online/offline | System → Overview: Start/Stop/Recreate, Start all/Stop all, Online/Offline | Partial; see stop and CPU differences |
| `config list/set/apply` | System → Configuration: edit, Save for later, Save and apply | Core settings pass; CLI sync commands missing |
| `secrets` list/show/renew | System → Secrets: list, show/copy, Renew | Core behavior pass |
| `model download/rename/rm` and default-model restore | System → Models: Download, Rename, Delete, Restore default models | Partial; local import/export missing |
| `export` / `import` create, restore and delete | System → Exports: New export, Restore, Delete, Info | Partial; verification and extra options missing |
| `research export` basics | Training Release stage and Publish to Chat | Partial; export options fixed |
| `research ui-account` create/reset/delete | Account panel | Covered; UI has additional account actions not in CLI |
| Images build/rebuild/upgrade/delete/pin/clean | System → Images | Partial; see image gaps |
| Volume inspection/deletion | System → Volumes | Pass for volumes only |

## CLI-only gaps

1. **`loaf research keep`** is unavailable in Luntu (`cli.py:3007`). The UI
   recognizes kept versions in export checks but cannot create one.
2. **`loaf research measure`** is unavailable in Luntu (`cli.py:2923`). The
   Evaluation page evaluates research models/checkpoints under `/models/...`,
   not the exported Ollama chat model or its `measure-<time>/measurement.json`
   result.
3. **Research export options differ.** The CLI supports
   `research export --quantization` and `--template`; Luntu fixes
   `EXPORT_QUANTIZATION = "Q8_0"` (`luntu/template.py:23`) and exposes no
   quantization or template selection.
4. **Local model import/export** (`loaf model import`, `loaf model export`,
   `cli.py:2108`, `cli.py:2155`) has no UI route or control. System → Models
   only downloads from Hugging Face, renames, deletes and restores defaults.
5. **Export verification and arbitrary inspection** are CLI/API-only:
   - `loaf export --verify`, `--sha256`, external archive/folder import,
     stdin import, `--with-project` and `--delete` mirror import have no UI
     control.
   - `loaf inspect` has guard endpoint `/system/backups/inspect` (`guard.py:862`)
     and proxy `/api/system/backups/inspect` (`app.py:1023`), and
     `system.inspectBackup()` exists (`web/src/lib/system.ts:226`), but no UI
     component calls it. The Exports Info popup only displays metadata from
     configured backup folders.
6. **`loaf build/upgrade --with-apt-repos`** is CLI-only. UI image commands
   use `_args()` defaults with `with_apt_repos=False` (`commands.py:1039`),
   so Configuration APT settings do not affect image builds through Luntu.
   `--no-cache` is also only covered per-image via Rebuild, not for all images
   or upgrades.
7. **Stop semantics differ and can block UI cleanup.** Luntu stop calls
   `cli.stop_command(..., remove_containers=False)` (`commands.py:350`,
   `commands.py:369`), while CLI `loaf stop` removes containers by default
   (`cli.py:2848`). Docker queries include stopped containers (`engine.py:80`),
   so they still count as using images and volumes; Luntu has no
   `loaf docker rm containers` equivalent to release them.
8. **No direct CPU-serving action.** `loaf run --cpu` / `restart --cpu` use
   the CPU Compose overlay and remember the choice. Luntu has no CPU toggle;
   the closest alternative is changing `images.ollama_mode=cpu` and rebuilding,
   a persistent recipe change.
9. **Per-image upgrade is not exposed.** `image.upgrade` exists in the typed
   command registry, but System → Images only offers Upgrade all
   (`images.upgrade`); 26 of 27 typed commands are referenced by the UI.
10. **Other CLI-only operations:** `loaf docker ps`/`rm` for raw
    containers/networks, `loaf config ui-2-cli` and `cli-2-ui`, `loaf clean`,
    `loaf setup`/`install`, `loaf package`, `loaf version`, `loaf docs`,
    `loaf completion`, `loaf test` and `loaf integration`.

## Luntu-only gaps

The reverse direction also lacks parity. Luntu exposes 48 API routes in
`luntu/app.py` (research-oriented routes for projects, datasets, sources,
prepare/generate, runs, checkpoints, evaluations, presets, downloads, promote
and export), while the CLI has only five `research` subcommands (`list`,
`export`, `measure`, `ui-account`, `keep`). `loaf` has no CLI commands for:

- creating, renaming or deleting training projects;
- uploading, importing, renaming or deleting datasets, or preparing source
  folders and generating QA datasets;
- creating, planning, cancelling or repeating training runs;
- selecting recipes, advanced schema overrides or presets;
- deleting checkpoints;
- running the Evaluation page's checkpoint and research-model evaluations;
- promoting a checkpoint into a research model.

## Follow-up work needed for complete parity

- Add UI actions for `research keep`, `research measure`, local model
  import/export, export verification/inspection, APT-repo image builds and CPU
  serving.
- Wire or document the unused backup inspection UI path.
- Expose per-image upgrade and `--no-cache`/all-image equivalents.
- Reconcile stop/container-removal semantics and give Luntu a container/network
  cleanup path.
- Decide whether Luntu-only research operations need CLI equivalents or whether
  CLI/Luntu parity is scoped to control-center operations only; if scoped,
  record that boundary explicitly in the requirements.
