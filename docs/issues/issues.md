# Problems to resolve

### Problems to resolve (do not remove header)

1. **System installer cache is not group-writable.** In the system
   deployment, `loaf setup` run by a `docker` group member creates
   `/var/lib/loaf/dist/install-cache/` with the user's umask (`drwxr-sr-x`).
   Other members of the group cannot then refresh the toolkit, Docker or test
   wheel caches. Proposed fix: create the system cache directories with mode
   `2770`, as the package does for `/var/lib/loaf`.

### Deferred items

+ [Deferred Ministral tool calls](../records/development.md#deferred-ministral-3b-tool-calls)

### Static analysis warnings

### Complexity audit (2026-12-02)

The low-risk condensation is done: `readiness.check` is split into section
helpers, the dead `compose_down` parameter and the unused `docs` import are
gone, and service/profile names live in `deployment.py`, which removes the
runtime `from .cli` import in readiness. Pre-1.0.0 compatibility shims
(`LEGACY_INSTALL_CACHE`, `cleanup.LEGACY_LINK`, `config.RENAMED`, the
`internet` network alias) are removed with their tests and docs.
`[tests] allow_legacy_terminal_bridge` is used by the terminal test harness and
stays. The high-risk items remain.

**High value, high risk — report only**

+ `cli.main` is 873 lines (`cli.py:1284`). Command handlers for run, transfer,
  setup, docker, docs and test would make it tractable; the behaviour must stay
  identical.
+ `transfer.backup` and `transfer.restore` are 142 and 164 lines
  (`transfer.py:1751,2012`). Per-type helpers would remove repeated staging and
  validation branches.
+ Configuration is maintained in three parallel maps: dataclass fields
  (`config.py:52`), `SECTIONS` (`config.py:386`) and `compose_variables`
  (`config.py:124`). Declarative option metadata could collapse them, but it
  risks hiding validators. In doubt.
+ The Open WebUI startup sync (`mcpo_connections.py`) and the restore cleanup
  script (`transfer.py:98`) both mutate the same SQLite settings, but one runs
  inside the WebUI image. Sharing a helper needs a container-boundary decision.
  In doubt.
