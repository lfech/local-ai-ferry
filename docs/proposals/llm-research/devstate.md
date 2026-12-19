# Development state of Luntu M0

[Hub](README.md) · [Luntu](luntu.md) · [To-do](todo.md) · [Author test](author-test.md)

State on 2026-12-19 01:42 CET. Commit 221e10c holds Luntu M0 as checked on CPU; the issue round 1–26, the GPU check, the follow-up fixes, the
independent audit fixes and the Luntu Release export job are in the working tree of branch `llm-research`, not committed (commits need the author's GPG key).
The main branch was not merged (author's choice). Details: [development record](../../records/development.md) and
[verification record](../../records/verification.md) of 2026-12-19 01:42.

## Where each part stands

| Part | State | Left to do |
| --- | --- | --- |
| Specification | RES-2, RES-3, SYS-7, RUI-2 … RUI-14, CFG-1, CFG-7, SRV-1, BAK-4, RST-5, EXP-1, EXP-6, MOD-5 changed with the author's approval | Verified requirements marked `[x]` and RUI-12 amended on 2026-12-18; author decisions: mark RUI-11 `[x]`, `cap_add` in luntu and the runner |
| Frontend (`docker/luntu/web/`) | Done: aligned with `app.py`, import from `data_dir`, evaluation choice and richer checkpoint statistics, memory-spill warning, Release Export form/name check/progress, connected dot-and-line run charts, Runs type/filter/sort, Models page Ollama models; `svelte-check` and build pass; `luntu_browser.py` mock checks pass in light and dark mode | None |
| Backend and runner | Done and audited: storage layout, download jobs, EvalScope checkpoint evaluation, privilege drop, audit fixes, WSL memory fallback, typed export job, Ollama API registration and name check; GPU training, out-of-memory retry and batch estimate checked on the RTX 4070 Ti SUPER; live export verified in the default deployment | More than one GPU; author decision on `cap_add` |
| loaf integration | Done: volumes and archive types, samples copy, config layering, tests registered, guides, issues 1–26 fixed and verified, shared API export registration path and CLI export | Author review and commit |
| Tests | Fast suite 1153 OK, 88 skipped; Debian package 2 OK; Swift CPU 3 OK, Model CPU 6 OK, Luntu GPU 3 OK, OpenLIT gate OK, browser workflow 6 OK, terminal cold restart 1 OK, research worker 7 OK; audit regression suites and live Luntu export verified | Author test on the GPU host (including the full browser workflow) |

## Next steps, in order

1. Author: review the working tree and commit it (the independent audit findings and the export task are fixed;
   the untracked `handover.md` and `config/research/datasets/neorv32-qa.jsonl` are working notes, not for a commit
   unless the author wants them).
2. Author decisions: mark RUI-11 `[x]`; decide whether `luntu` and the runner keep `cap_add: [DAC_READ_SEARCH, SETUID,
   SETGID]` (outside issue 3).
3. Reword the history in "Author decisions of 2026-12-18" and the file plan of the contract (8.1; add `files.py`,
   `metrics.py`, `workers/`, `POST datasets/import`, the `val_dataset` plan field, run status `missing`) once the code
   is final. The contract is specification: ask the author first.
4. Author test on the GPU host ([author test](author-test.md)), including the full browser workflow suite.

## Environment notes

- No test images, containers, volumes or networks are kept: the rx test assets and the old `loaf-wftest_download`
  network were removed. Docker's build cache rebuilds the CUDA worker in about a minute.
- The author's default deployment was rebuilt and restarted at 23:20 for the live export check; it now serves the
  exported `qwen2.5-0.5b-instruct-test:latest` (failed export run `r959176f5a85c` remains in the Luntu ledger). The
  temporary baseline model for the NEORV32 measurement was removed. Test runs should not overlap: concurrent
  namespaces can exhaust the default Docker address pool.
