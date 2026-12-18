# Environment and key files in config/: unification proposal

Temporary proposal, dated 2026-12-18. Not approved. Delete after the author's decision. Requirement and specification changes need author approval (AGENTS.md).

Scope: observed in the `llm-research` checkout by reading `python-package/src/loaf/*.py`, `data/compose*.yml`, `data/config/config.ini`, `docs/specification/requirements.md` and `config/`. No secret values were read or copied. Modes and owners are from `stat`. Observation is marked as such; inference is labelled.

## 1. Inventory

Files present in `config/` today (names, modes and owners only):

| File | Mode / owner | Format | Created by (loaf) | Read by | Config key |
| --- | --- | --- | --- | --- | --- |
| `terminal-server.key` | 0600 lukas | 64 hex chars (bearer key) | `setup.py` `loaf setup terminal-server-key` (cli.py:1680, config.read_terminal_secret) | Open WebUI and terminal-server services as Compose `secret` (compose.yml:261, compose.terminal-webui.yml:6,10); loaf itself | `[terminal_server] secret_file` (config.ini:176) |
| `insight-openlit.env` | 0600 lukas | `VAR=value` env file, 4 keys: CLICKHOUSE_PASSWORD, INIT_DB_PASSWORD, NEXTAUTH_SECRET, LOAF_OPENLIT_ADMIN_PASSWORD | `setup.ensure_insight_secrets` via `loaf setup insight-key` (cli.py:1698) | Compose `env_file` of `insight-openlit-clickhouse` and `insight-openlit` (compose.yml:352, 380) through `LOAF_INSIGHT_OPENLIT_SECRET_FILE`; loaf parses it (insight.py:200-225) | `[insight.openlit] secret_file` (config.ini:286) |
| `research-ui.accounts` | 0600 lukas (0640 in system) | `NAME:scrypt$...` lines | `training.write_accounts` via `loaf research ui-account NAME` (training.py:258, 280-290) | gate only, Compose `secret` `research-ui-accounts` (compose.yml:550, 590-591) through `LOAF_RESEARCH_UI_ACCOUNTS_FILE` (cli.py:368) | `[research.ui] accounts_file` (config.ini:257) |
| `research-ui.accounts.passwords` | 0600 lukas | `NAME:password` plain text | `training.write_accounts(..., shared=False)` (training.py:289, 302); header `PASSWORDS_HEADER` (training.py:202) | no container (RUI-3); read by `loaf secrets -v` (cli.py:2292-2298, training.read_passwords) | none, derived by `training.passwords_file()` (training.py:229) |
| `research-ui.signing.key` | 0600 lukas (0640 in system) | 64 hex chars | `training.ensure_ui_keys` (training.py:423-440), path constant `SIGNING_KEY` (training.py:42) | Luntu (compose.yml:439) and gate (compose.yml:550) as Compose `secret` `research-ui-signing`; env `LOAF_RESEARCH_UI_SIGNING_KEY_FILE` (cli.py:369) | none, fixed constant |
| `luntu-runner.key` | 0600 lukas (0640 in system) | 64 hex chars | `training.ensure_ui_keys` (training.py:423) constant `RUNNER_KEY` (training.py:43) | Luntu (compose.yml:439) and research runner (compose.yml:503) as Compose `secret` `luntu-runner-key`; env `LOAF_RESEARCH_UI_RUNNER_KEY_FILE` (default `/dev/null`, compose.yml:597) | none, fixed constant |
| `mcpo.json` | 0644 lukas | JSON MCP server definitions, no secrets seen (`clock` via uvx) | user-written; default in `data/config/mcpo.json` | Open WebUI MCPO (`mcpo.py`) | `[mcpo] config_file` (config.py:594) |
| `config.ini`, `config.local.ini`, `models.ini` | 0644 / local 0644 | settings | packaged defaults plus user | loaf | CFG-1 layers |
| `.run.lock` | 0660 | empty lock file | loaf locks | loaf | none |

Other key-like material not in `config/`: `WEBUI_SECRET_KEY_FILE` (compose.yml:91) is inside the `chats` volume, not a file loaf manages. `.env` is read by Compose only with `[launcher] docker_env_enable` (config.py:501, cli.py:321).

Gitignore (observation): all secret files above are ignored (`git check-ignore`), via `terminal-server.key`, `insight-openlit.env` and `/config/**/*.key` in `.gitignore`. `mcpo.json` is tracked (no secrets).

## 2. Where each file is handled

| Path | Export (`transfer.py`) | Backup and restore | `loaf secrets` (cli.py:2311, service_credentials cli.py:2270) | Debian system deployment |
| --- | --- | --- | --- | --- |
| terminal-server.key | Archived as `terminals/terminal-server.key` (transfer.py:89) and restored with `restore_terminal_key` (transfer.py:3151-3165); excluded from config export (`config_secret_paths`, transfer.py:1066-1074) | Yes, in the terminal archive type | Listed, value with `-v` | `postinst` creates it in `/etc/loaf` with `0640`, group docker (data/packaging/debian/postinst:20-23) |
| insight-openlit.env | Archived as `telemetry/openlit-secrets.env` (MANAGED_SECRETS, transfer.py:91-92); restored by `restore_managed_secret` (transfer.py:3169-3182) | Yes, in `telemetry` type | Listed, with `-v` value | `postinst` runs `setup insight-key` on first install only (postinst:25-27) |
| research-ui.accounts | Excluded from config export (transfer.py:1068); not archived in any type | No. Luntu volumes (`luntu`, `research-datasets`, `models-training`) hold no accounts | Listed by name, values only as hash | Group docker, 0640, in system data dir (inference, see section 5) |
| research-ui.accounts.passwords | Excluded from config export (transfer.py:1072) | No | Shown with `-v` (cli.py:2292-2298) | Not mounted, 0600 |
| research-ui.signing.key | Excluded from config export (transfer.py:1073); not archived | No. A restored host generates new keys, so old accounts sign-ins break (inference) | Listed by name | Created on first `research ui` prepare |
| luntu-runner.key | Excluded from config export (transfer.py:1074); not archived | No | Listed by name | As above |

Config export excludes all secret paths, whatever suffix, by resolved path (`config_secret_paths`, transfer.py:1066-1080; test `test_config_export_excludes_configured_secrets_whatever_their_suffix`, tests/test_transfer.py:964). Cleanup protects `terminal-server.key` (cleanup.py:22, 128) but not the Luntu files (observation, risk for `loaf clean --full` if the Luntu files are inside a deleted directory; no removal code seen for them).

## 3. Constraints that force separation

| Constraint | Requirement | Effect |
| --- | --- | --- |
| Luntu must not see the accounts file or the passwords | RUI-2, RUI-5, RUI-3 | Accounts and passwords go to the gate only. Separate Compose `secret` entries are needed |
| Gate must not see passwords | RUI-3 | The passwords file is a separate file, never mounted |
| Luntu and runner get only the runner key; the gate gets the signing key but not the runner key | RUI-2, RUI-10 | Two keys, each mounted to only the services that need it |
| Containers mount individual files, not directories | SYS-6 (least privilege: only needed mounts) | A `config/secrets/` directory mount would expose all files to any service that mounts it |
| Bind mounts keep host owner and mode; gate runs as owner of accounts (training.gate_user, training.py:~470) | CFG-5, RUI-3 | Owner and group rules must stay per file |
| System deployment: group `docker` readable keys, setgid dirs 0750/2770 | CFG-5, PKG-5 | Mode scheme must be shared |
| Export must exclude credentials | RUI-3, CFG-7 | Exclusion list in `config_secret_paths` must stay |
| Image-level secret consumption | SYS-7 (upstream unchanged) | OpenLIT and ClickHouse read env vars from `env_file`; changing them to `/run/secrets` needs image changes |

Historical spread (not forced): one fixed `config/` for all files; three different naming styles (`*.key`, `*.env`, `accounts`); `secret_file` keys in three sections with different semantics (`terminal_server`, `insight.openlit`, `research.ui accounts_file`); the env file uses a different format from the others; and the Luntu keys are not configurable at all while the other secrets are.

## 4. Options

### Option A: one `config/secrets/` directory, one file per secret, one settings key

- Layout: `config/secrets/terminal-server.key`, `openlit.env`, `research-ui.accounts`, `research-ui.accounts.passwords`, `research-ui.signing.key`, `luntu-runner.key`. Names are fixed by loaf and never configured per file.
- Config: one key `[secrets] dir = config/secrets` (default). The `secret_file` and `accounts_file` keys are removed from `terminal_server`, `insight.openlit` and `research.ui`. Compose still gets one env var per file, generated from `dir` (already the pattern used for `LOAF_*_FILE`).
- Compose: unchanged shape. Top-level `secrets:` keep one entry per file, pointing into `dir`. Per-file mounts keep least privilege.
- Permissions: one rule in one function (`secrets.mode_for(path, system)`): 0600 owner in a project, 0640 group `docker` in a setgid system folder. Replaces `shared_mode`, `ensure_insight_secrets` and `ensure_ui_keys` with one generator.
- Export: `config_secret_paths` becomes "everything under `dir`", a single rule. This also fixes the observed risk that new secret files are not excluded until added to the list.
- Backup: `transfer` archives `dir` as one member `secrets/<name>` per file, restored with the existing `restore_managed_secret` logic.
- `loaf secrets`: lists the directory, one row per fixed name.
- Debian: `postinst` creates `/etc/loaf`-side items unchanged, and sets `dir` in `/etc/loaf/config.ini` to a system path (open question, section 5).
- Migration: one-time move. `loaf secrets migrate` or a documented `mv` of the files and an edit of the keys. No shim (GEN-4). Or regenerate Luntu keys and accounts, since they can be recreated with `ui-account`. Terminal and OpenLIT files are moved, not regenerated, because clients hold their values.
- Risks: a wrongly set `dir` could leave two stores; the config key change breaks any scripts reading `secret_file`; the Luntu accounts must move with their keys or sign-ins break.

### Option B: one `config/secrets.env` store, derived per-service files at start

- One file, `KEY=value` lines, holds every secret. `loaf` writes per-service files (`accounts`, `signing.key`, `runner.key`, `openlit.env`, `terminal-server.key`) to a generated folder at each `loaf run`, and Compose mounts those.
- Config: one key `[secrets] file = config/secrets.env`.
- Least privilege: the generated per-service files are what containers see, so the mounts are unchanged. The store itself is never mounted.
- Permissions: the store is 0600; generated files follow the current rules.
- Export and backup: only the store plus the generated folder is excluded; the store is archived as one member.
- Migration: one-time conversion of each file into the store. The accounts file is multi-line `NAME:hash` pairs, so it is not a flat `KEY=value` format; it must be stored base64 or as a multi-line value, which makes the store unreadable by hand.
- Risks: the store is a new single point of failure; `loaf secrets -v` must parse it; a crash between write and derive leaves stale per-service files; it does not reduce the number of files a human sees, and it moves the owner/group problem to the generated files. Conflicts with CFG-7's "by name and location" wording.
- Verdict: not recommended.

### Option C: Compose `secrets:` for all, and drop `env_file`

- Move OpenLIT and ClickHouse to file-based secrets: the 4 OpenLIT values become `/run/secrets/*` files, and `docker/insight-openlit*` start scripts read them. `loaf secrets` stays as is.
- Keeps the per-file Compose model already used by terminal and Luntu.
- Changes: `compose.yml:352, 380` (`env_file` to `secrets:`), `docker/insight-openlit*/start.sh` (read files, export env in the shell), `insight.py` (`SECRET_NAMES` unchanged, file layout changes), tests in `test_requirements.py::test_insight_secrets_are_created_once`.
- Least privilege: improves OpenLIT (values no longer in container env, visible with `docker inspect`).
- Does not unify the directory, the config keys or the export rules. It only removes the one `env_file` case.
- Risk: changes upstream images' entry points (SYS-7 "no patching of upstream" concerns for OpenLIT start scripts, which already exist as loaf-owned glue).

## 5. Recommendation

Option A, scoped to the file layout and the key naming, with the Compose per-file `secrets:` model kept as it is (it already gives least privilege). Option C can follow later as a separate change. Option B is not recommended.

Expected code changes for A (after approval):

| Area | Change |
| --- | --- |
| `config.py` | Add `secrets_dir` setting (`[secrets] dir`); remove `terminal_server.secret_file`, `insight.openlit.secret_file`, `research.ui.accounts_file` as user keys; keep the names as derived properties |
| `training.py` | Constants `SIGNING_KEY`, `RUNNER_KEY`, accounts and passwords names under `secrets_dir`; one generator in place of `ensure_ui_keys` and `write_accounts` modes |
| `insight.py` | `secret_file()` derives from `secrets_dir`; `read_secrets` unchanged |
| `setup.py` | One function creating a secret with the shared mode rule (`ensure_insight_secrets` and `ensure_ui_keys` merge into it) |
| `cli.py` | `LOAF_*_FILE` variables derived from the directory; `secrets_command` and `service_credentials` read the directory |
| `transfer.py` | `config_secret_paths` becomes "everything in `secrets_dir`"; `MANAGED_SECRETS` and `TERMINAL_KEY` replaced by `secrets/<name>` members; migration for archives with old member names must be refused (GEN-4), so only current archives import |
| `cleanup.py` | Protect `secrets_dir` as a whole (replaces `PROTECTED_NAMES` entry for the single key) |
| `data/config/config.ini` | Replace the three `*_file`/`accounts_file` keys with `[secrets] dir` |
| `data/compose.yml`, `compose.terminal-webui.yml` | Top-level `secrets:` file paths from `${LOAF_SECRETS_DIR}` (one variable) |
| `data/packaging/debian/postinst`, `postrm`, `README.Debian` | Path names only; behaviour unchanged |
| `.gitignore` | One line `config/secrets/` replaces the per-file rules |
| Tests | `test_config.py`, `test_training.py` (ui keys, passwords), `test_transfer.py` (config export exclusion 964, 2392), `test_secrets.py`, `test_luntu_gate.py` (owner and group rules), `test_setup.py`, `test_cleanup.py`, `test_requirements.py` |
| Docs | `docs/configuration.md`, `docs/transfer.md`, `docs/troubleshooting.md`, `docs/debian.md`, `docs/research.md`, `docs/issues`, `docs/records` |

Least privilege, export exclusion, system deployment and backup are preserved because the per-file Compose mounts, the exclusion-by-directory rule and the existing modes stay; only the location and the key names change.

Migration (no shim, GEN-4): a one-time `mv` of the six files into `config/secrets/` plus removal of the three old keys from the project's `config.ini`/`config.local.ini`, or regenerate Luntu's keys and accounts with `loaf research ui-account`. Terminal and OpenLIT files are moved, not regenerated, because clients hold their values. Old archives that carry the old member names are refused with a message naming the replacement.

## 6. Requirements and specification that would change

Author approval needed before any edit (AGENTS.md "Always ask the author before changing anything there").

| ID | Current wording (short) | Change needed under Option A |
| --- | --- | --- |
| CFG-5 | Settings, keys and imported installers are owner-only in a project; group `docker` in the system deployment, new directories 0750 | Name the secrets directory; file rule unchanged |
| CFG-7 | `loaf secrets` lists ... by name and location | Location becomes `secrets_dir/<name>` |
| RUI-3 | Accounts are `NAME:scrypt` lines in `[research.ui] accounts_file`; passwords file beside it | Key name `accounts_file` removed; file under `secrets_dir` |
| INS-3 | `loaf setup insight-key` creates passwords and keys once | Path wording only |
| TRM-1 | Terminal server needs a valid bearer key | Path wording only, if mentioned |
| CFG-6 | Terminal key survives Debian upgrade | Path wording only |
| SYS-6 | Least privilege, mounts | No change expected (per-file mounts kept) |
| PKG-5 | Upgrade paths; data layout may change before v1.0.0 | No change (GEN-4 allows) |
| docs/specification/testing.md, development.md | Test and workflow mentions of key paths | Check on approval |

## 7. Open questions for the author

1. Keep per-service key names (`research-ui.signing.key`) or rename to `signing.key` inside the directory?
2. Should `secrets_dir` be fixed (not configurable) to avoid two stores? Recommended: configurable, default `config/secrets`, with the system deployment default `/etc/loaf/secrets` or the data dir (inference: the Debian packaging keeps only `terminal-server.key` in `/etc/loaf` today, and the Luntu files sit in the project's `config/`, so the system location of Luntu files needs checking in `assets.system_directories()`).
3. Is Option C (remove OpenLIT `env_file`) wanted in the same cycle?
4. Migration: move the Luntu keys (keeps accounts valid) or regenerate them (breaks sign-ins until `ui-account` runs again)?

## 8. Risks and observations

- Observation: restoring a backup on a new host yields new Luntu keys and no accounts (not archived). Sign-ins break unless the accounts are recreated. Possibly intended, not documented as such.
- Observation: `loaf clean --full` does not protect the Luntu files explicitly (cleanup.py:22 protects only the terminal key). Not verified whether they are reached by the clean paths.
- Observation: `.gitignore` covers all secret files, but `config/mcpo.json` is tracked with no secrets. Fine, but a future MCP server with a token would need a rule.
- Risk: the key-name mismatch between `secrets:` entries and `LOAF_*_FILE` env vars (cli.py:363-369) is easy to break when names change; tests needed for each.
- Uncertainty: the exact system data path of `config/` for Luntu files in the Debian deployment was inferred from `assets.deployment_path`, not run.
- No runtime test was run. All statements are from reading source and `git check-ignore`/`stat`.
