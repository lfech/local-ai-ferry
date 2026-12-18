# Development state of Luntu M0

[Hub](README.md) · [Luntu](luntu.md) · [To-do](todo.md) · [Author test](author-test.md)

State on 2026-12-18 when the developers were stopped because the usage ended. Nothing is committed: the whole change
is in the working tree of branch `llm-research` (commits need the author's GPG key). The main branch was not merged
(author's choice).

## Where each part stands

| Part | State | Left to do |
| --- | --- | --- |
| Specification | RES-2, RES-3, SYS-7, RUI-2 … RUI-14, CFG-1, CFG-7, SRV-1, BAK-4, RST-5, EXP-1, EXP-6, MOD-5 changed with the author's approval | Mark requirements `[x]` once verified |
| Frontend (`docker/luntu/web/`) | Done: SvelteKit 3.5.3 static build, hash router, themes, stepper, Advanced drawer with YAML, run view with SSE, downloads; `svelte-check` 0 errors; Playwright check against the mock server passes | Datasets imported from `data_dir` (storage layout 8.2) and the evaluation-dataset field (RUI-7) are not in the UI yet |
| Backend and runner (`docker/luntu/luntu/`, `Dockerfile`, `docker/swift/schema.py`) | **Stopped mid-work.** API, ledger, runner, autobatch, schema dump and gate signing exist; `loaf/luntu:rx` was built shortly before the stop; it was starting the services in `rx` and fixing a multipart helper in its tests | No final report. Unknown how far these are done: alignment with the frontend's API use, `/opt/luntu` image layout, privilege drop after reading the keys, storage layout (`research-datasets` volume, imports from `/data`), online download jobs, EvalScope evaluation (RUI-7). Review the diff before continuing |
| loaf integration (Compose, CLI, config, transfer) | Done for the first round (Luntu and runner services, gate in `loaf/luntu`, secrets, `gpus`, `online` as download jobs, `loaf publish` removed). **Stopped mid-work** on the follow-ups | Storage layout: `research-datasets` volume, `samples/` copy, archive types `research-datasets` and `luntu`; it was adding transfer tests. Config: `config.ini` reset to built-in defaults, `config.local.ini` / `models.local.ini` layering, example `docs/examples/config/config.local.ini` and the author's `config/config.local.ini` exist but are unreviewed |
| Browser workflow test | Training step ported to Luntu; checked against the mock server only | Run against the real deployment |
| Documentation | Guides, research hub, author test and dependency record describe Luntu; historic passages adapted | Settings table in `configuration.md` after the config reset; storage layout and local config files in the guides; records |

## Fast suite at the stop

`../.venv/bin/python -m unittest discover -s tests -t .`: 186 failures, 78 skipped.

- 176 × `test_every_test_belongs_to_a_group_of_its_kind`: the new `tests/test_luntu_*.py` are not yet registered in
  `testgroups.py`.
- 10 × `test_settings_table_lists_every_setting_with_its_shipped_value`: `configuration.md` still shows the old
  shipped values (`ollama_mode`, `default_volumes_included`, the `enabled` switches, `apt_keep_default_sources`).

## Next steps, in order

1. Review the unreviewed work of both stopped developers (`git diff`, the untracked `docker/luntu/`,
   `tests/test_luntu_*.py`, `config/`, `docs/examples/config/`), and check `config/config.local.ini` keeps the
   author's deployment as before.
2. Finish the backend items above and the integration follow-ups; register the Luntu tests in `testgroups.py`.
3. Update `configuration.md`, the research guide and the transfer guide for the storage layout and the local files.
4. End-to-end test on CPU in the `rx` namespace: build, sign in, upload, train a tiny model, checkpoint, export,
   measure; then the browser workflow test.
5. Verification, the independent audit, the development and verification records.
6. Reword the history in "Author decisions of 2026-12-18" and the file plan of the contract (8.1) once the code is
   final.
7. Author test on the GPU host ([author test](author-test.md)).

## Environment notes

- Images left for the next session: `loaf/luntu:rx` (built during the stop window, unverified), `local/pw:rx`,
  `loaf/swift:rx-cpu`. A leftover test volume `loaf-v2-luntu` was removed.
- The author's default deployment showed `loaf-terminal-server-1` restarting at the stop. It runs from the existing
  images, not from this change, but check it before the next `loaf run`: the next run reads the reset `config.ini`
  plus `config/config.local.ini`.
