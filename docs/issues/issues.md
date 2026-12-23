# Problems to resolve

### Problems to resolve (do not remove header)

### Issue 34: Failed sign-ins record the typed name (2026-12-23)

A failed sign-in records the name that was typed, and every account allowed to view the system sees it in Activity.
A password typed into the name field by mistake would show there. This follows RUI-4. Options: keep it, record only
known account names, or mask unknown names. Needs an author decision.

### Issue 33: Permission to read all research shows only the own lists (2026-12-23)

The permission `r.all` promises "Trainings, datasets and jobs of every account" (`accounts.py`) and CTL-10 says every
account's research is visible. The backend serves another account's run, its curves and the compare page by ID, but
the lists of projects, runs, datasets, checkpoints and evaluations hold only the account's own items, and other
accounts' projects answer 404. Options: list other accounts' items read-only for `r.all`, or narrow the permission
and CTL-10 to opening runs by ID. Needs an author decision.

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

### Deferred items

### Static analysis warnings

### Complexity audit
