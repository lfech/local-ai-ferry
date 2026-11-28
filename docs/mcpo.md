# MCPO tool server

MCPO connects pinned npm Model Context Protocol servers to Open WebUI as
OpenAPI tools. It is disabled by default. To prepare a deployment, copy the
[example definition](examples/mcpo.json) into the configuration directory
and enable MCPO in the same `config.ini`. MCPO requires Docker Engine 26
or newer and WebUI sign-in.

```ini
[mcpo]
enabled = true
config_file = mcpo.json
include_in_backup = true
npm_registry = https://registry.npmjs.org/
```

Relative definition paths start in the selected configuration directory.
An absolute path is also accepted. The registry is used during preparation
and can point at a LAN npm mirror. The mirror must serve both package
metadata and the package tarballs. Use a registry URL without credentials.

```bash
cp docs/examples/mcpo.json config/mcpo.json
loaf build
loaf run online
loaf run offline
```

The first online start prepares the tools and then starts serving. It
creates a per-package lock file, installs from that lock with lifecycle
scripts disabled, and checks that each server initializes and lists tools
with networking disabled. Preparation has no access to deployment data or
credentials. It publishes only a complete generation to the deployment's
`mcpo` volume. An online start prepares again when the definition or image
changes. An offline start uses a matching generation from that volume.
If it is missing, the launcher reports an error before switching profiles.

The runtime uses a private Docker network shared with Open WebUI, publishes
no host ports, and runs as UID 10000 with a read-only root filesystem. It
runs installed entry points directly with Node. Open WebUI registers one
bearer-authenticated tool connection per alias. Administrators can grant
access under **Settings → Integrations → External Tool Servers**. Turning MCPO off stops the service and
removes its managed connections when WebUI next starts.

[Configuration](configuration.md) ·
[Open WebUI tool connections](https://docs.openwebui.com/features/extensibility/mcp/) ·
[MCPO v0.0.21](https://github.com/open-webui/mcpo/releases/tag/v0.0.21)

## Definition fields

Use a JSON object with one `mcpServers` map. Each alias starts with a
lowercase letter and may contain lowercase letters, digits, hyphens and
underscores. Each entry accepts these fields.

| Field | Meaning |
| --- | --- |
| `command` | `npx` |
| `args` | `["-y", "package@X.Y.Z", ...]`, followed by the server's arguments. Scoped npm names are allowed. |
| `bin` | Executable name from the package metadata. Required when the package exports several executables. |
| `disabledTools` | Tool names to omit from the generated API. |
| `env` | String values for non-secret settings. `{state}` expands to the tool's writable directory inside the container. |
| `env_files` | Environment names mapped to filenames in that tool's state directory. The runtime reads owner-only regular files when it starts. The tool must be able to initialize and list tools during preparation before these files are available. |

Each tool has a separate working directory inside the same trust domain.
For a protected value, stage the file in the tool's directory under
`state/<alias>/` in the MCPO volume, owned by UID 10000 and mode 0600.
Loaf includes that state in an MCPO backup. Use a separate deployment for
tools that require different trust or access boundaries.

## Example for hardware, VHDL and firmware

The example adds a persistent design-traceability graph. Use it to connect
a board revision, a schematic net, an FPGA top-level port, an FPGA pin and
the firmware peripheral that uses them. Add observations with local
schematic, issue or CI artifact URLs so those facts can be checked against
their sources. A second chat can query those relationships without sharing
its terminal workspace with the first. The example leaves compiler,
simulation and repository operations in Open Terminal and works with only
an offline prepared package. It does not fetch the referenced URLs.

[Design-traceability example](examples/mcpo.json) ·
[Knowledge Graph Memory server](https://github.com/modelcontextprotocol/servers/tree/main/src/memory)

## Transfer the tools

Include `images` and `mcpo` in a backup that must run without the registry
on the destination. The `mcpo` type captures the definition in use, the
installed packages, lock files, tool state and the bearer key. When restored,
its definition is placed at `mcpo.json` in the selected configuration
directory. Saved WebUI access grants move with the `webui` type.

[Archive types and exclusions](transfer.md#select-archive-types) ·
[MCPO verification](specification/testing.md#mcpo-checks)
