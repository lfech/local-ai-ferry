# Session handoff for Claude

2026-12-10, Europe/Berlin. The author asked Codex to write this handoff and finish the session.

## Author decisions and checkout

- Work in `/prj/local-ai-ferry-research` on `llm-research`, with HEAD at `15986f7`. The author explicitly chose to proceed on this branch without merging the one main-only commit, and approved the relevant architecture specification update.
- Remove the shared login service. The loaf administrator manages accounts independently in Open WebUI, OpenLIT and future MS-SWIFT. The earlier request to stop for proposal review was followed by explicit approval to implement.
- Work is uncommitted. Preserve the pre-existing edits in `.claude/settings.json` and `.codex/config.toml`. No default Docker deployment, user accounts or production data were changed.
- Start with `AGENTS.md`, `.codex/agents/`, `docs/specification/development.md`, and the P0.2 items in `docs/proposals/llm-research-todo.md`. The latter records what is closed and what evidence remains. Historical evidence in the prior handoff describes the old Rauthy design.

## Changes in this working tree

- Removed the Rauthy service, Docker build and Compose overlay, generated runtime secrets, proxy sites, backup type, retired image and volume inventory, and the published account-facing research API. The operator research API stays on controller loopback with the research bearer key. Legacy run owner IDs and stored run data remain intact.
- Open WebUI uses its own credentials, with native first-admin onboarding, public registration disabled and admin-created accounts. On an existing volume with the old sign-in marker, startup restores the native password form while preserving native database IDs, chats and model grants. There is no email-based auto-linking. The upgrade guide requires using the old release for backup and stop, waiting 30 minutes for legacy WebUI sessions to expire, and disabling native API keys during cutover until the administrator reviews and revokes old keys.
- When vLLM is enabled, WebUI signs inference requests for the active Ollama gateway and the vLLM gateway. Signing uses the current native account, and the vLLM gateway checks the alias grant and deployment pin. vLLM and its gateway share a dedicated internal backend network. `loaf setup inference-key` creates the local private signing key. That key is destination-local and is recreated after a fresh restore. Backup and restore replay explicitly stop vLLM when applicable.
- OpenLIT uses the one instance administrator supported by pinned OpenLIT 2.2.0. Its gate uses the native session and role for raw dashboard access, blocks public registration and keeps the separate OTLP receiver. The bootstrap credential applies once to the existing native administrator or the seeded fresh account. Password changes using the native profile survive restart.
- Legacy archives containing the login item or its image are rejected before publishing anything. The error directs the operator to recover with the prior release. Docker resource removal preserves the retired image and login volume. See `docs/upgrade.md#switch-to-native-application-accounts` and `docs/transfer.md`.
- Updated the guides, active proposal/TODO, approved architecture and development record. Moved older entries from development, verification and testing records into `docs/records/archive.tar.gz` at entry boundaries.

## Evidence and how to reproduce

- Documentation suite passed all 7 cases with `cd python-package && ../.venv/bin/python -m unittest -q tests.test_documentation`. `git diff --check` passed. Both editable installation and the 0.12.0 wheel built offline from the existing wheel cache. The wheel is in `/tmp/loaf-native-check-wheel`.
- Independent audit rendered startup, profile switch and Ollama-only restore Compose plans with Compose 2.26.1. Only vLLM and its router were attached to the dedicated backend bridge. The stale opt-in fixture configuration argument and the backup/restore stop and key-setup guidance found in the audit were corrected.
- Native Docker tests in `python-package/tests/test_docker_native_accounts.py` passed in disposable projects with the pinned WebUI and OpenLIT builds. The WebUI check created two users and private chats, simulated the former sign-in configuration on the existing database, and checked that native sign-in, user IDs and private chats survived recreation. Public signup and cross-account and administrator chat access/export were denied.
- OpenLIT passed a same-volume cutover from the exact previous password gate, an actual container restart after changing the native password, and cold tar copies of both the pre- and post-upgrade SQLite and ClickHouse volumes into new volume pairs. The checks preserved native account IDs, profile, roles, project and a real OTLP span. The old gate cookie and upstream default password were rejected and ordinary users could not access raw telemetry. This rehearsed the containers and volume handling without the full loaf archive orchestration or Rauthy.
- Focused assertions, grant checks, settings, transfer and resource tests passed. The opt-in GPU fixture now carries a same-session revocation assertion. GPU tests require a compatible local vLLM image, staged model and GPU. No actual GPU inference was run this session.
- The initial `loaf test --badges` used an existing 0.11.0 editable environment, leaving a notice mismatch, and exposed one stale readiness image assertion that was fixed. A rerun used the current 0.12.0 checkout installed in `/tmp/loaf-native-verification-env` from cached wheels. See `docs/records/testing.md` for the latest generated result and `data/tests/test.log` for the detailed output.

## Remaining verification

- Full end-to-end migration and cold restore through loaf with one legacy Rauthy-backed fixture spanning WebUI chats, OpenLIT telemetry and research runs. The component-level rehearsals described above do not establish that combined gate. The optional native WebUI cold-copy check was delegated near handoff time. Use the latest verification entry before assuming it finished.
- Live signed vLLM inference with cross-account alias denial and same-session grant revocation. Read `python-package/tests/test_docker_vllm.py` and use isolated image tags, volumes and ports. The CPU research fixture now uses the native OpenLIT login flow but its full reference workload was not rerun here.
- Open WebUI configured for Ollama document embeddings cannot use the managed signing router for that internal unsigned path. The current guide documents choosing a separate embedding provider. Any future upstream patch requires explicit author approval.
- MS-SWIFT provisioning, execution isolation and credential recovery remain P2 work. No shared research-account API replacement is exposed.
