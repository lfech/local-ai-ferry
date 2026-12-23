# Problems to resolve

### Problems to resolve (do not remove header)

Issues 31, 33 and 34 were fixed on 2026-12-23.

### Issue 32: Command guard remains host-root equivalent by design (2026-12-22)

The command guard must hold the Docker socket and writable project, config and backup mounts to run typed Compose,
backup and restore commands, so a compromise of the guard process or a bug in a privileged helper is still host-root
equivalent. The 2026-12-22 mitigations removed arbitrary host bind-mount helpers, confined host-file and inspection
paths to configured folders, added gate-signed actor tokens for guard and runner calls, and recorded an audit trail.
Options for further isolation: split validation/API from a minimal executor service, put a Docker socket proxy in front
of the daemon, or narrow the guard's writable mounts per command; each changes the architecture/specification and needs
an author decision.

Author decision 2026-12-23: loaf's own socket proxy (`loaf/dockerproxy.py`), one per client. Done in v0.14.0 for the
runner (RUI-10): `luntu-runner-proxy` holds the socket without a network and enforces the runner's calls and worker
template; the runner runs as Luntu's user without the socket. Open for the next cycle: the command guard (Compose
bodies, BuildKit `/grpc` and `/session` upgrades, attach streams, label-scoped ownership, bind allow-list from the
deployment's folders) and the Open Terminal provisioner (`terminal-server`), which still mount the raw socket. Also open: the runner's rename, promote and export helpers mount `models-research` and `models-training` whole and writable; moving them to subpaths would let the proxy refuse whole writable mounts.

### Deferred items

### Static analysis warnings

### Complexity audit
