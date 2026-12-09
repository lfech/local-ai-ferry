# Upstream Docker dependencies

[Active issues](issues.md) · [Resolutions](resolutions.md) · [Development workflow](../specification/development.md)

Behavior of Docker and of the upstream images that loaf relies on and does not control, as of 2026-12-06 on the
`llm-research` working tree. The author deferred these findings. Nothing here is scheduled until the author moves it
to the [active issues](issues.md). Until then, pinned images keep the findings that an image update triggers from
appearing. [Pinned images](../configuration.md#pin-image-versions)

## Scales

| Value | Likelihood within a year | Impact |
| --- | --- | --- |
| 5 | Already happens, or a published release does it | Data loss or lost isolation |
| 4 | Expected | Deployment unusable or not transferable, or isolation weakened |
| 3 | Possible | One service or function fails |
| 2 | Unlikely | Build fails or services restart; nothing is lost |
| 1 | Remote | Display only |

Risk is likelihood × impact. **Breaks** tells what triggers it:

- **Any time**: a Docker upgrade on the host, a rebuild or normal use, without a change in loaf.
- **Image update**: a new version in `[images]` or in a Dockerfile.

## Findings

| ID | loaf relies on | Affected part of loaf | Breaks | Likelihood | Impact | Risk |
| --- | --- | --- | --- | --- | --- | --- |
| [D5](#d5-open-webui-stored-settings) | Open WebUI's `config` rows keep their names | Terminal key sync and restore cleanup: [mcpo_connections.py](../../python-package/src/loaf/data/docker/open-webui/mcpo_connections.py) | Image update | 5 | 3 | **15** |
| [D6](#d6-internal-networks) | `internal`, `inhibit_ipv4`, `isolated` and `enable_icc` isolate containers | Every internal network and the chat containers: [compose.yml](../../python-package/src/loaf/data/compose.yml), [provisioner.py](../../python-package/src/loaf/data/docker/terminal-server/provisioner.py) | Any time | 3 | 5 | **15** |
| [D7](#d7-open-webui-source-patches) | The patched Open WebUI functions are the only way to sign in and to reach models | Login and signed inference: [patch_webui_login.py](../../python-package/src/loaf/data/docker/open-webui/patch_webui_login.py) | Image update | 3 | 5 | **15** |
| [D11](#d11-open-webui-environment-settings) | Open WebUI still reads each environment setting | Chat privacy, password sign-in and offline mode in [compose.yml](../../python-package/src/loaf/data/compose.yml) | Image update | 3 | 4 | **12** |
| [D16](#d16-open-webui-tables) | Open WebUI's SQLite tables `chat`, `user`, `function` and `model` keep their columns | Terminal workspaces, chat traces, model tools | Image update | 3 | 3 | **9** |
| [D17](#d17-open-terminal-internals) | Open Terminal's Python functions and API paths stay | Command time limit, idle stop and folders: [runner.py](../../python-package/src/loaf/data/docker/terminal-server/runner.py) | Image update | 3 | 3 | **9** |

## Upstream history

### D5 Open WebUI stored settings

**History:** Open WebUI 0.13.5, the release after loaf's 0.13.4, renames `terminal_server.connections` to
`machines.connections` at startup. loaf then no longer finds the row and reports no error: a changed terminal key does
not reach WebUI, and a restore without the terminal server keeps its connection. In June 2026 the whole `config` table
changed to one row per setting. [Open WebUI 0.13.5](https://github.com/open-webui/open-webui/releases/tag/v0.13.5)

**Checked:** the rename is in 0.13.5's `config.py`. The other ten setting names that were looked up are unchanged.

### D6 Internal networks

**History:** the meaning of these options changed in most major releases:

| Engine | Change |
| --- | --- |
| 25.0 | Containers on internal networks lose their default route; a regression cut traffic inside them |
| 25.0.5, 26.0 | Host access to internal networks restored; external DNS blocked |
| 28.0 | `isolated` mode added; unpublished ports blocked from outside; no gateway address reserved with `inhibit_ipv4` |
| 29.0 | Firewall rules rewritten; without the userland proxy, containers reach ports that other networks publish; experimental nftables |

loaf already switches between `inhibit_ipv4` and `isolated` at Engine 28. `mcpo-control` always uses `inhibit_ipv4`.
[Engine 25.0](https://docs.docker.com/engine/release-notes/25.0/) ·
[Engine 28](https://docs.docker.com/engine/release-notes/28/) ·
[Engine 29](https://docs.docker.com/engine/release-notes/29/)

### D7 Open WebUI source patches

The build stops when one of the 25 patched texts is missing, which is safe. It cannot notice a new sign-in method or
model route beside the patched ones.

**History:** one text differs in each checked release before 0.13.4. Open WebUI published six releases in November
2026.

**Checked:** all 25 texts match 0.13.4 and 0.13.5; 24 match 0.12.0, 0.12.3, 0.12.5 and 0.13.0 to 0.13.3.

### D11 Open WebUI environment settings

Open WebUI ignores a setting whose name it no longer knows. For `ENABLE_ADMIN_CHAT_ACCESS`, `ENABLE_ADMIN_EXPORT` and
`ENABLE_PASSWORD_AUTH`, the default could then open access without an error.

**History:** 0.13.4 removed `ENABLE_DIRECT_CONNECTIONS` and `ENABLE_DIRECT_INTEGRATIONS`. 0.13.5 renames the terminal
settings and still accepts the old names.
[Open WebUI 0.13.4](https://github.com/open-webui/open-webui/releases/tag/v0.13.4)

**Checked:** nine privacy, sign-in and feature settings still exist in 0.13.5.

### D16 Open WebUI tables

The terminal server reads chat owners and accounts directly from WebUI's database, and deletes the folders of accounts
that are gone. It removes nothing while the account list is empty or unreadable.

**History:** 0.13.5 moves chat messages to their own table and cannot go back to the old format. The columns of `chat`
and `function` that loaf uses are unchanged.
[Open WebUI 0.13.5](https://github.com/open-webui/open-webui/releases/tag/v0.13.5)

### D17 Open Terminal internals

The runner replaces Open Terminal's function `create_runner` to enforce `command_seconds`. If Open Terminal starts
commands another way, the limit ends without an error.

**History:** 49 releases in November 2026. Since 0.14.3, multi-user mode rejects requests without a user ID. loaf pins
0.17.20 by digest. [Open Terminal releases](https://github.com/open-webui/open-terminal/releases)

**Checked:** `create_runner`, `config.init` and the used API paths still exist in 0.18.9.

## Scope of the checks

Checked on 2026-12-06 with Engine 26.1.5 and Compose 2.26.1 on the WSL2 development host, and with Engine 29.10.1,
Compose 5.8.0 and Buildx 0.39.1 in a disposable nested daemon. Upstream history comes from release notes, source code
and pull requests. The test containers and networks and the nested Docker image were removed; the `loaf` deployment
was not changed.
