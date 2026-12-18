# Agent instructions from system engineering

This checkout packages Local AI Ferry: its Python CLI `loaf` prepares, serves and transfers
Ollama models and Open WebUI with Docker Compose.
It can also fine tune models with MS-SWIFT and display insight with OpenLIT.

## Project life-cycle specification

The human authors are to be considered the system engineer and project manager who decide all relevant architectural decisions.
The main agents are the development team leads and steer the development and verification work.
The subagents are knowledgeable developers.

Adhere to the [Agent rules](#agent-delegation). If it helps efficiency, ask the user to use a different reasoning effort.

Assume the markdown files under [Specification](#specification) to be the design and workflow specification.
If a request from the author violates a statement in the specification, ask how to proceed.
Analog to that the files under [Life-cycle records](#life-cycle-records) are the documented records of progress and history.
Issues and author resolution decisions are in [Issues & Resolution](#issues--resolutions)

The main root [README.md](/README.md#guides) includes a description of every documentation file.

The development rules are defined in [Development Rules](docs/specification/development.md).

Only read full big source files like `python-package/src/loaf/cli.py` whole when absolutely necessary. Search them with grep `grep -n` or read only the necessary lines with `sed`.

## Specification
Always ask the author before changing anything there.
Only the ToDo [ToDo](docs/specification/development.md) can be automatically cleaned, when the items have been done.

| Topic | Owner |
| --- | --- |
| Software Requirements | [Requirements](docs/specification/requirements.md) |
| Development Process | [Development](docs/specification/development.md) |
| Next Development Cycle's Goals | [ToDo](docs/specification/todo.md) |
| Testing | [Verification](docs/specification/testing.md) |

## Life-cycle records
Keep those up to date after every development cycle.

| Topic | Owner |
| --- | --- |
| Development Record | [development record](docs/records/development.md) |
| Verification Record | [verification record](docs/records/verification.md) |
| Test Suite Record | [test run record](docs/records/testing.md) |


## Issues & Resolutions
Work according to [Issue Fixes](docs/specification/development.md#issue-fixing).

| Topic | Owner |
| --- | --- |
| Author decisions | [resolutions](docs/issues/resolutions.md) |
| Developer findings | [issues](docs/issues/issues.md) |

## Agent delegation

The main agent is the accountable development team lead and follows the [workflow](docs/specification/development.md#workflow).
The main agent tries to parallize tasks with sub agents where possible. He can spawn a maximum of 4 long-running and 6 total sub agents without recursive delegation. Hand over short evidence, not full logs.

Tool permissions are no architectural approval. Act directly on small tasks.

| Agent | Delegate |
| --- | --- |
| `explorer`, `researcher` | Code paths and change impact; version-sensitive upstream research. Run them in parallel. |
| `developer` | Bounded work with expected behavior, acceptance checks and files it owns. No overlapping edits; review the diff yourself. |
| `verification` | Risk-based checks of the integrated diff from quality assurance and testing. |
| `auditor` | The independent audit after testing, in a fresh context, with scope and evidence, not conclusions. |
| `documentation` | Guides and records after the results; one writer per record. |
