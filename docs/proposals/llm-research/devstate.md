# Development state of Luntu M0

[Hub](README.md) · [Luntu](luntu.md) · [To-do](todo.md) · [Author test](author-test.md)

State on 2026-12-18 15:35 CET. Commit ef0c34e holds the work up to the first stop; everything since is in the working
tree of branch `llm-research`, not committed (commits need the author's GPG key). The main branch was not merged
(author's choice). Details: [development record](../../records/development.md) and
[verification record](../../records/verification.md) of 2026-12-18 15:35.

## Where each part stands

| Part | State | Left to do |
| --- | --- | --- |
| Specification | RES-2, RES-3, SYS-7, RUI-2 … RUI-14, CFG-1, CFG-7, SRV-1, BAK-4, RST-5, EXP-1, EXP-6, MOD-5 changed with the author's approval | Verified requirements marked `[x]` and RUI-12 amended on 2026-12-18; open: RES-3, RUI-11 (GPU), MOD-5 (model export live) |
| Frontend (`docker/luntu/web/`) | Done: aligned with `app.py`, import from `data_dir`, evaluation choice, evaluation per checkpoint; `svelte-check` 0 errors | Re-run `luntu_browser.py` against the mock after the last small edit |
| Backend and runner | Done and audited: storage layout, download jobs, EvalScope checkpoint evaluation, privilege drop, audit fixes | GPU behaviour (autobatch, out-of-memory retries) |
| loaf integration | Done: volumes and archive types, samples copy, config layering, tests registered, guides | Issues 19 to 23 and 25 |
| Tests | Fast suite 859 OK; Luntu image tests 212 OK; CPU end-to-end test and live rx deployment passed | GPU run |

## Next steps, in order

1. Author: review the working tree and commit it.
2. Author decisions: issue 3 (gate and Luntu capabilities), issues 19 to 23 and 25.
3. Reword the history in "Author decisions of 2026-12-18" and the file plan of the contract (8.1; add `files.py`,
   `metrics.py`, `workers/`, `POST datasets/import`, the `val_dataset` plan field, run status `missing`) once the code
   is final. The contract is specification: ask the author first.
4. Author test on the GPU host ([author test](author-test.md)), including the full browser workflow suite.

## Environment notes

- Images kept for the next session: `loaf/luntu:rx` (current working tree), `loaf/swift:rx` (the worker to use; it has
  EvalScope and `schema.py`), `local/pw:rx`. `loaf/swift:rx-cpu` is stale (no EvalScope, no `schema.py`).
- No rx containers, volumes or networks are left. The author's default deployment was not touched.
