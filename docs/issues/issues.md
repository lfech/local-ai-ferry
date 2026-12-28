# Problems to resolve

### Problems to resolve (do not remove header)

Issues 31, 33 and 34 were fixed on 2026-12-23.

### Issue 32: Command guard remains host-root equivalent by design (2026-12-22, reduced 2026-12-27)

The command guard needed the Docker socket and needs writable project, config and backup mounts to run typed Compose,
backup and restore commands, so a compromise of the guard process or a bug in a privileged helper is still host-root
equivalent. The 2026-12-22 mitigations removed arbitrary host bind-mount helpers, confined host-file and inspection
paths to configured folders, added gate-signed actor tokens for guard and runner calls, and recorded an audit trail.
Options for further isolation: split validation/API from a minimal executor service, put a Docker socket proxy in front
of the daemon, or narrow the guard's writable mounts per command; each changes the architecture/specification and needs
an author decision.

Author decision 2026-12-23: loaf's own socket proxy (`loaf/dockerproxy.py`), one per client. Done for the runner in
v0.14.0 and for the command guard (`luntu-guard-proxy`) and the Open Terminal provisioner (`terminal-server-proxy`) on
2026-12-27: only the three proxies mount the raw socket, and none has a network. The runner's helpers mount subpaths;
its proxy accepts the whole models volume writable only for the image's own rename and promote scripts.

Accepted: the guard still builds the images that the proxies run. Done 2026-12-28: it sees the project's code read-only.
Open: it writes the installer cache, from which `loaf setup` installs on the host. [What remains](../threat-model.md#what-a-taken-over-command-guard-can-still-do) ·
[next step](../proposals/improvements.md#1-checked-installer-cache)

### Deferred items

### Static analysis warnings

### Complexity audit
