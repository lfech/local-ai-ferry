# Repository guide

This checkout packages Local AI Ferry: its Python CLI `loaf` prepares, serves and transfers
Ollama models and Open WebUI with Docker Compose. Start with [README.md](README.md).

## Development style

The authors are to be considered the system engineer who decide all relevant architectural
decisions.
The agents are the knowledgeable developers who shall lay focus on the following development
goals before any functionality:
- no confusing or misleading CLI -> intuitive design and naming
- correctness and safety of code regarding sensitive offline environments
- reduced complexity and simplicity while keeping full functionality
- understandability of code before ressource effectiveness - if ressources are not central

Assume the markdown files under `docs/specification` to be the design specification.
If a request from the author violates one statement there, please ask how to proceed.
All other files in `docs/` directly are to be updated by the agent.

The specification for the development cycle lays in `docs/specification/todo.md`.

Put all development iteration descriptions into dated entries with newest-first ordering into
`docs/records/development.md`.
`loaf test --badges` records automated suite results in `docs/records/testing.md`.
Record verification scope, findings and follow-up checks in `docs/records/verification.md`.

## Development rules for agents

- Only read big source files like `python-package/src/loaf/cli.py` whole when absolutely necessary.
  Search them with Grep or `grep -n`, or read only the lines you need with an offset and limit.

More development rules are set in [Development Rules](docs/specification/development.md#development-rules).

## Documentation map

| Topic | Owner |
| --- | --- |
| Commands and options | [CLI reference](docs/cli-help.md) |
| Settings, defaults and override order | [Configuration](docs/configuration.md), [working](config/config.ini) and [packaged](python-package/src/loaf/data/config/config.ini) `config.ini` |
| Model selection, serving modes and failure handling | [Serving and model selection](docs/launcher.md) |
| Model choices and context estimates | [Models](docs/models.md), [working](config/models.ini) and [packaged](python-package/src/loaf/data/config/models.ini) `models.ini` |
| Host preparation: NVIDIA driver, Docker, Docker access and WSL2 | [Debian](docs/debian.md) |
| Installation channels, offline Python installation and the Debian package | [Installation](docs/installation.md), [Debian package sources](python-package/src/loaf/data/packaging/debian/), [Debian build script](scripts/build-deb.sh) |
| Upgrades of each channel, the terminal server and old deployment names | [Upgrade](docs/upgrade.md) |
| systemd | [Host integrations](docs/integrations.md) |
| Open WebUI settings, functions, access, reverse proxies, Continue and Tether | [Open WebUI](docs/open-webui.md) |
| Open Terminal workspaces | [Terminal server](docs/terminal-server.md) |
| Archives, backup and restore | [Transfer](docs/transfer.md) |
| Release builds and the standalone executable's build | [Releases](docs/releases.md) |
| Operational problems | [Troubleshooting](docs/troubleshooting.md) |

## Life-cycle records
Keep those up to date after a development cycle.

| Topic | Owner |
| --- | --- |
| Development Record | [development record](docs/records/development.md) |
| Verification Record | [verification record](docs/records/verification.md) |
| Test Suite Record | [test run record](docs/records/testing.md) |

## Specification
Always ask the author before changing anything there.
Only the ToDo [ToDo](docs/specification/development.md) can be automatically cleaned, when the items have been done.

| Topic | Owner |
| --- | --- |
| Software Architecture | [Architecture](docs/specification/architecture.md) |
| Development Process | [Development](docs/specification/development.md) |
| Next Development Cycle's Goals | [ToDo](docs/specification/development.md) |
| Testing | [Verification](docs/specification/testing.md) |

# Issues & Resolutions
Work according to [Issue Fixes](docs/specification/development.md#issue-fixing).

| Topic | Owner |
| --- | --- |
| Author decisions | [resolutions](docs/issues/resolutions.md) |
| Developer findings | [issues](docs/issues/issues.md) |
