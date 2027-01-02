# MCPO tool server

[Project overview](../../README.md) · [Configuration](configuration.md) · [CLI reference](cli-help.md)

MCPO connects pinned npm and Python Model Context Protocol servers to Open WebUI as
OpenAPI tools. The `[mcpo] enabled` setting selects whether it runs; the
shipped defaults leave it off
([shipped defaults](configuration.md#settings-and-shipped-defaults)). To prepare a deployment, copy the
[example definition](../examples/mcpo/mcpo.code.json) into the configuration directory
and enable MCPO in Luntu's Configuration page. MCPO requires Docker Engine 26
or newer and WebUI sign-in.

The shipped `config/mcpo.json` contains only the **Time and Date** tool, the
simplest everyday tool for models with basic tool calling. `mcpServers` must
contain 1 to 16 servers; an empty `{}` is rejected. Copy an example definition
for more tools.

```ini
[mcpo]
enabled = true
config_file = mcpo.json
npm_registry = https://registry.npmjs.org/
```

Relative definition paths are checked in the selected configuration directory,
then in the system and packaged configuration layers.
An absolute path is also accepted. The registry is used during preparation
and can point at a LAN npm mirror. The mirror must serve both package
metadata and the package tarballs. Use a registry URL without credentials.

```bash
cp docs/examples/mcpo/mcpo.code.json config/mcpo.json
loaf build
loaf download mcpo
loaf run offline
```

Download prepares a generation for the current definition and MCPO image.
It installs npm packages from per-package locks with lifecycle scripts
disabled. For Python, it uses uv to resolve PyPI wheels into hash-checked
locks and installs each tool in its own virtual environment. It checks that
each server initializes and lists tools with networking disabled before
publishing a complete generation to the deployment's `mcpo` volume.
The installer has no deployment data or credentials.

Download prints each tool alias and pinned package. Installer and probe logs
appear for failed tools. The command still attempts the remaining tools in
that stage. If any download or probe fails, the command lists the
failed aliases and exits with an error. Publishing requires every tool to pass.

Both serving profiles require a matching prepared generation. Repeat the
download whenever the definition or the image changes. A missing
generation stops the command before it switches profiles.
If preparation reports that the MCPO image lacks Python tool support,
rebuild it with `loaf build` or import a compatible image before retrying.
[Download parts](cli-help.md#download)

The runtime uses a private Docker network shared with Open WebUI, publishes
no host ports, and runs as UID 10000 with a read-only root filesystem. It
runs the installed entry points with Node or Python. Open WebUI registers one
bearer-authenticated tool connection per alias. Administrators can grant
access under **Settings → Integrations → External Tool Servers**. Turning MCPO off stops the service and
removes its managed connections when WebUI next starts.

### Default tools in new chats

With MCPO enabled, `[openwebui] mcpo_tools = all` preselects every enabled Loaf
MCPO connection for all models. Existing tool access grants apply. Set
`mcpo_tools = none` and restart the deployment to clear those preselected
tools. Users with access can still select MCPO tools for a chat. This works
with the updated bundled Open WebUI image in both serving profiles.
[Open WebUI model defaults](https://docs.openwebui.com/features/workspace/models/#model-defaults)

[Configuration](configuration.md) ·
[Open WebUI tool connections](https://docs.openwebui.com/features/extensibility/mcp/) ·
[MCPO v0.0.21](https://github.com/open-webui/mcpo/releases/tag/v0.0.21)

## Definition fields

Use a JSON object with one `mcpServers` map. Each alias starts with a
lowercase letter and may contain lowercase letters, digits, hyphens and
underscores. Each entry accepts these fields.

| Field | Meaning |
| --- | --- |
| `displayName` | Optional single-line label in Open WebUI. A new connection without a label uses the alias with hyphens replaced by spaces. |
| `command` | `npx` for npm or `uvx` for Python. |
| `args` | npm takes `["-y", "package@X.Y.Z", ...]` and accepts scoped package names. Python takes `["--from", "package==VERSION", "console-script", ...]` or `["--from", "package==VERSION", "python", "-m", "module", ...]`. Use an exact numeric package version for Python tools. Append tool arguments after the entry point. |
| `bin` | npm executable name from the package metadata. Required when the package exports several executables. |
| `disabledTools` | Tool names to omit from the generated API. |
| `env` | String values for non-secret settings. `{state}` expands to the tool's writable directory inside the container. |
| `env_files` | Environment names mapped to filenames in that tool's state directory. The runtime reads owner-only regular files when it starts. The tool must be able to initialize and list tools during preparation before these files are available. |

Keep the alias when renaming a tool with `displayName`. After preparing the
edited definition and restarting, Open WebUI updates the label and keeps
the connection's enabled state and access grants. Omitting `displayName`
keeps an existing connection's saved label.

Each tool has a separate working directory inside the same trust domain.
For a protected value, stage the file in the tool's directory under
`state/<alias>/` in the MCPO volume, owned by UID 10000 and mode 0600.
Loaf includes that state in an MCPO export. Use a separate deployment for
tools that require different trust or access boundaries.

## Example definitions

`docs/examples/mcpo/mcpo.code.json` is the recommended set for
general coding and long reasoning; copy it and enable MCPO as shown above.
All examples work offline after preparation. Keep only the entries you want
before downloading.

- **Long Reasoning** tracks hypotheses and next checks for a hard problem. The
  example disables thought logging. [Sequential Thinking](https://github.com/modelcontextprotocol/servers/tree/main/src/sequentialthinking)
- **Code Knowledge Graph** keeps entities and relationships such as modules,
  symbols, tests and their findings across chats. The example disables the
  delete tools. [Knowledge Graph Memory](https://github.com/modelcontextprotocol/servers/tree/main/src/memory)
- **Coding Tasks** is a shared task list for a change, review or refactor. The
  example disables permanent deletion. [Todokit 2.1.0](https://www.npmjs.com/package/@j0hanz/todokit-mcp/v/2.1.0)
- **Scratch Files** reads and writes files only in its own state directory, for
  snippets and notes that Open Terminal does not need to own.
  [Filesystem](https://github.com/modelcontextprotocol/servers/tree/main/src/filesystem)
- **Code Results (SQLite)** records measurements, query results and comparisons.
  The example limits paths to this tool's state directory and disables
  arbitrary SQL writes, schema statements, schema imports and table drops.
  [SQLite tools](https://github.com/spences10/mcp-sqlite-tools#tools)
- **Time Zones** converts timestamps when coordinating a handoff or comparing
  logs. [Time MCP server](https://pypi.org/project/mcp-server-time/)

`docs/examples/mcpo/mcpo.python.json` shows both supported Python forms: a console
script and `python -m`. Use it to check the pin and launcher for a Python tool.

### Hardware, VHDL and firmware set

Use `docs/examples/mcpo/mcpo.hardware.json` alongside Open Terminal for hardware
work. It keeps the Design Traceability, Review Tasks, Time Zones,
Troubleshooting Plan and Bench Results entries described below.

**Design Traceability** adds a persistent graph. Use it to connect a board
revision, a schematic net, an FPGA top-level port, an FPGA pin and the
firmware peripheral that uses them. After checking the pin assignment in
the terminal, ask the model to record the relationship and its schematic
revision. Store local schematic, issue or CI artifact URLs as references.
[Knowledge Graph Memory](https://github.com/modelcontextprotocol/servers/tree/main/src/memory)

**Review Tasks** — after running a hardware build in the terminal, ask the
model to add “Review timing report” as a high-priority testing task. Another
chat can list it or mark it complete. The example disables permanent deletion
through the tool. [Todokit 2.1.0](https://www.npmjs.com/package/@j0hanz/todokit-mcp/v/2.1.0)

**Troubleshooting Plan** — ask the model to compare two explanations for a
failed build and track which checks would distinguish them. Run the checks in
Open Terminal and use the planning tool to revise the next steps as results
come in. The example disables the server's thought logging.
[Sequential Thinking](https://github.com/modelcontextprotocol/servers/tree/main/src/sequentialthinking)

**Bench Results (SQLite)** — after measuring build times or board test results
in Open Terminal, give the measurements to the model and ask it to create a
results table, insert the measurements and compare runs with a read query. In
another chat, ask it to open the database by name and query those results.
The example limits file paths to this tool's state directory and disables
arbitrary SQL writes, schema statements, schema imports and table drops.
[SQLite tools](https://github.com/spences10/mcp-sqlite-tools#tools)

## Transfer the tools

Include `images` and `tools` in an export that must run without the registry
on the destination. The `tools` type captures the definition in use, the
installed packages, lock files, tool state and the bearer key. When imported,
its definition is placed at `mcpo.json` in the selected configuration
directory. Saved WebUI access grants move with the `chats` type.

[Archive types and exclusions](transfer.md#select-archive-types) ·
[MCPO verification](../specification/testing.md#mcpo-checks)
