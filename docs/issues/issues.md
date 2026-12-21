# Problems to resolve

### Problems to resolve (do not remove header)

### Issue 32: Command guard remains host-root equivalent by design (2026-12-22)

The command guard must hold the Docker socket and writable project, config and backup mounts to run typed Compose,
backup and restore commands, so a compromise of the guard process or a bug in a privileged helper is still host-root
equivalent. The 2026-12-22 mitigations removed arbitrary host bind-mount helpers, confined host-file and inspection
paths to configured folders, added gate-signed actor tokens for guard and runner calls, and recorded an audit trail.
Options for further isolation: split validation/API from a minimal executor service, put a Docker socket proxy in front
of the daemon, or narrow the guard's writable mounts per command; each changes the architecture/specification and needs
an author decision.

### Issue 31: Restored accounts can lock out a deployment when archived IDs differ (2026-12-21)

Restoring `luntu` applies the archived passwordless accounts list to the live settings database. Accounts whose ID
matches keep their stored password hash; archived IDs that do not exist yet are added blocked with the no-password
hash (they need a new password through the host). Restoring an archive whose administrator IDs match no live
administrator therefore leaves every restored administrator blocked with no usable password, and deleting the
previous accounts locks the deployment out of Luntu. Options: keep the current administrator until a new password is
set, generate and display a password, or leave the current behaviour. Needs an author decision.

Issues 27–30 were fixed on 2026-12-18.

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
