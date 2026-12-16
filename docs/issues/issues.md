# Problems to resolve

### Problems to resolve (do not remove header)

Found by the whole-program review, traceability audit and coverage analysis of 2026-12-16
([verification record](../records/verification.md)). Each item names its proposed fix.

1. **Packaged defaults turn on optional services.** `config/config.ini` is the packaged defaults layer (symlinked
   into the package) and sets `enabled = true` for the terminal server (holds the Docker socket), MCPO, web search
   (queries third-party engines whenever a route exists) and insight. SYS-5 says optional services are off by
   default, and SYS-2 says nothing leaves the host by default. Proposed fix: ship `false` for all five and keep
   them on only in the developer's own project settings.
2. **The research web UI has a route out through online Ollama.** `compose.research-llm.yml` joins `ollama-connected`
   to `research-llm`; that container is on the outbound `connected` network, so an operator of the web UI (who can
   run any command) can make Ollama pull from an attacker's registry with data in the URL. This violates RUI-5. Proposed fix:
   only `ollama-offline` joins `research-llm`; `research measure` needs the offline profile; a compose test asserts
   that no service on `research-llm` has another network.
3. **The research gate runs as root with `CAP_DAC_READ_SEARCH`** (`compose.yml` `research-ui-gate`). With that
   capability Docker's seccomp profile allows `open_by_handle_at`, a known host-file read escape. Proposed fix: run the gate
   as the accounts file's owner, `cap_drop: ALL`, no added capability; a test inspects `User` and `CapAdd`.
4. **Browser cookies are shared across loopback ports.** Open WebUI, the research gate and OpenLIT are all printed as
   `http://localhost:PORT`. Cookies ignore the port, so the 12-hour research session cookie reaches Open WebUI (its
   Functions and Tools see request cookies) and `gate.js` forwards every cookie to OpenLIT. Proposed fix: publish and
   print the research gate as `http://127.0.0.1:PORT`; `gate.js` forwards only OpenLIT's own cookies.
5. **A failed import after a research export cannot be retried.** The second run with the same `--as` is refused
   because `exports/NAME` exists; an OOM kill during the merge leaves `exports/NAME/merged` behind (EXP-3).
   Proposed fix: the worker writes `exports/.pending-NAME` and renames it at the end, loaf removes stale pending
   folders, and an export with a manifest but without `chat-import.json` resumes with the import only.
6. **The export worker can write all of `exports/`** while it converts checkpoint files that web UI operators wrote
   (EXP-3; measure already gets only its export's folder). Proposed fix: loaf creates `exports/NAME` and mounts only
   that subpath.
7. **The `config` export type leaves out `research/datasets/`.** After an import the web UI has no `/datasets` and
   `research measure --dataset` fails without a warning. Proposed fix: archive `research/datasets/*.jsonl` with
   `config`.
8. **Research commands read Ollama's on-disk layout and `ollama show` text** (`training.chat_exists`,
   `DIGEST_SCRIPT`, the `FROM ...sha256-` match; also `import-models.py`, `readiness.py`), against "no dependencies
   on version-changeable behavior in upstream images". Proposed fix: use Ollama's HTTP API (`/api/tags` digest,
   `/api/show`), with the model volume read only when Ollama does not run.
9. **Research workers run outside the project lock and without a namespace label**: a concurrent `loaf export
   models-training` can save a half-written GGUF, and `loaf docker ps/rm` cannot see the workers. The non-`ask_docker`
   path of `loaf run` copies the UI datasets before it takes the lock. Proposed fix: hold the lock around the worker
   runs and the dataset copy; label workers with the namespace.
10. **Smaller research findings.** The gate's one-second failure delay is not held per sign-in slot, so parallel guesses
    are limited only by scrypt (RUI-4's purpose); the accounts file is always owner-only, also in the system deployment
    whose administrators share a group (CFG-5 against RUI-3); datasets keep their source mode, so an owner-only file of
    a user other than 1000 is unreadable in the UI; `research measure` does not check after the run that Ollama still
    served the export's GGUF. Proposed fixes: keep the slot through the delay; owner and group read in the system
    deployment; copy datasets with mode 0644; check the digest again and discard the measurement on a change.
11. **Migration code before v1.0.0** (GEN-4, PKG-5): `mcpo_connections.py` `FORMER_LOGIN_MARKER` rewrites settings of
    former shared-login deployments; `provisioner.py` `legacy_runner` handles older runner images. Proposed fix:
    remove both.
12. **Refusals of old names** (about 60 lines: `RENAMED_PARTS`, `RENAMED_OPTIONS`, `RETIRED_SETTINGS`,
    `RETIRED_TYPES`, "loaf offline is now loaf run offline", ...). They keep no old behavior but GEN-4 says "without
    shims". Proposed fix: keep them and add to GEN-4 that a removed name is refused with its replacement.
13. **Orphan files**: `/commit` (an old commit message), `python-package/tests/restore_destinations_check.py`,
    `web_search_live.py` and `web_search_e2e.py` (run by no runner, not in testing.md). Proposed fix: remove `commit`
    and `restore_destinations_check.py`; list the two web search scripts in testing.md.
14. **Requirement status against tests.** No test cites a requirement ID. Checked but untested or only by inspection:
    RUI-4 (429 limit, failure delay, sign-in log), WUI-3 (no `BYPASS_MODEL_ACCESS_CONTROL`), NET-5 (telemetry opt-out
    variables), CFG-6 (dpkg upgrade), PKG-3 (installed tamper check), REL-3, RES-3, RUI-8, SYS-2, SYS-7, ACC-1, PKG-5,
    OLL-3. Implemented with unit tests but unchecked until a Docker run: IMG-3, WUI-1, MOD-1, MOD-5, EXP-5, BAK-1/3–7,
    RST-1/4–6. REL-1 is an operator procedure that no code enforces. Proposed fix: a fast test per untested item where
    possible, the Docker suites in a disposable namespace to settle the unchecked ones, REL-1 reworded as a procedure.
15. **Largest untested code** (fast suite 83.5 % of lines): the research gate's request handling (`gate.py`
    `application`), `transfer.validate_mcpo_payload`, the terminal-key and MCPO import branches, `mcpo.docker_run` and
    `prepare`, `swift/export.py` (0 %), the `dist/` cleanup, `signing.verify_executable`, `locks.runtime_cleanup_lock`,
    `mcpo/runtime.py` (24 %), the `testing.py` runner that writes the badges. Proposed fix: fast tests with temporary
    files and aiohttp's test server, in this order.
16. **`docs/architecture.md`** still shows `loaf import` and the volume `ollama`; they are `loaf model import` and
    `models`. Proposed fix: rename both in the diagram.
17. **`research export` prints about 420 lines of upstream output** (`swift export`, llama.cpp progress bars) without
    `-v`, unlike loaf's other stages. Proposed fix: capture the worker's output and show its tail on failure, as other
    stages do; stream it with `-v`.
18. **Telemetry volumes are created with insight disabled** (`loaf-rx-telemetry*` in the M1 walk). Proposed fix: create
    them only with the insight services.

### Deferred items

+ [Deferred Ministral tool calls](../records/archive.tar.gz)

### Static analysis warnings

### Complexity audit

+ `cli.main` (836 lines) parses, validates, plans and dispatches every mode in one block, with the research UI
  preparation in two branches. Proposed: one handler per mode that receives Scope and Compose; locking in one wrapper.
+ `cli.plan` (155 lines) combines three tri-state service flags with stop/recreate sets. Proposed: one
  `OptionalServices` value computed once.
+ `transfer.py` (3186 lines) mixes archive validation, Docker volume I/O and review tables. Proposed: split into three
  modules.
+ `training.py` runs three Python programs from strings in the Ollama image, and `checkpoint_kind` repeats
  `export.py`'s checks. Proposed: ship them as files and share one checkpoint classifier with `export.py`.
