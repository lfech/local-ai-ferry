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
| `system-engineer-junior` | Very hard questions of any agent that would otherwise need the author, within the specification and the author's decisions. |
| `system-engineer-senior` | The same with more reasoning: the hardest questions, and those that the junior could not settle. |

## Role rules
Repository-specific rules for the generic role prompts in `.claude/agents`, `.kilo/agents` and `.codex/agents`. General rules (backward compatibility, regex patching, upstream image patches, default namespace, clean-up) are in [Passive Rules](docs/specification/development.md#passive-rules); requirement ids are in [Requirements](docs/specification/requirements.md).
The venv is `data/.venv`. Fast test: `cd python-package && RUN_DOCKER_TESTS=0 ../data/.venv/bin/python -m unittest -bv tests.<module>`. Test only with `--namespace NAME` of your own.

- **developer**: read requirements.md, development.md, todo.md, the matching docs/issues/issues.md item and its resolution. Keep the checkout, standalone, wheel and Debian channels, the settings database seeded from the packaged `luntu.ini`, the data folder of each deployment (CFG-9) and the CPU/GPU paths consistent. Keep the per-directory OS lock (LCH-1), namespace separation, validate-before-mutate, rollback and data/credential protection. Register new test modules in `python-package/src/loaf/testgroups.py`. CLI options are documented only in `docs/cli-help.md`.
- **verification**: read testing.md, the matching architecture and `docs/records/quality-assurance.md` sections, and the latest entries of `docs/records/verification.md` and `docs/records/testing.md`. Baseline `source data/.venv/bin/activate && loaf test` (each test under 2 s), then targeted `-bv` cases; `loaf test --check-deps` lists prerequisites. Opt-in groups (`RUN_DOCKER_TESTS`, `RUN_GPU_TESTS`, `RUN_CPU_TESTS`, `RUN_TERMINAL_SERVER_TESTS`, `RUN_MCPO_TESTS`, `RUN_CATALOG_TESTS`, `RUN_BROWSER_TESTS` = 1; `loaf test --cpu`) need built images (`loaf build`), `nvidia-smi` for GPU and internet for catalog and browser. Concurrent namespaces can exhaust Docker's address pool. Debian package checks run on Debian 12 and 13. `loaf test --badges` only when assigned; it rewrites `docs/records/testing.md`, `docs/badges/` and the README badge links.
- **documentation**: CLI options live only in `docs/cli-help.md`, other topics in the guide the README.md guide table maps them to. After guide changes run `cd python-package && ../data/.venv/bin/python -m unittest tests.test_documentation`. Record headings `## YYYY-MM-DD HH:MM CET — Title` (verification: scope, environment, expected, observed, skips, timestamp with timezone). `docs/records/testing.md` is written only by `loaf test --badges`; `docs/proposals/done/llm-research/author-test.md` results are the author's. Keep issue headings such as "### Problems to resolve (do not remove header)". Remove a todo.md entry only after verified completion and parent confirmation. Keep records at 500 to 1000 lines; above 1000 move the oldest entries unchanged into `yyyymmdd-<record>.md` in `docs/records/archive.tar.gz`.
- **ui-developer**: keep the backend/CLI contract; no GPU/VRAM limit violations; use disposable namespaces or mocks only.
- **auditor**: follow the audit prompt in [development.md](docs/specification/development.md#audit); use `docs/records/quality-assurance.md` as risk backlog; never test in the default namespace.
- **overseer**: constraints to verify: disposable namespaces or mocks, default namespace untouched, no GPU/VRAM limit violations. Significant UI redesigns go to a proposal file (for example `luntu-changes.md`) instead of the UI.
- **system-engineer-junior**, **system-engineer-senior**: subagents report their question to the main agent, which passes it on with the evidence. They decide only what the [Specification](#specification) and the [author decisions](docs/issues/resolutions.md) leave open, and act on their own within that. Changing the specification and patching upstream images still need the author. The main agent notes their decisions in the development record as "system engineer decision" and reports them to the author.
- **explorer**: entry points `cli.py` (main parses, validates, plans, dispatches; plan computes service flags), `config.py` (settings and their defaults), `store.py` and `luntu.py` (settings database through Luntu), packaged files in `python-package/src/loaf/data/` (compose*.yml, docker/); tests under `python-package/tests`, groups in `testgroups.py`. Flag Docker namespace, project OS lock, install channel (checkout, standalone, wheel, Debian), offline/online, CPU/GPU; cite ids such as CFG-1, LCH-1.
- **researcher**: read docs/architecture.md, todo.md and `docs/issues/dependencies.md` (D-numbered inventory, e.g. D21 Ollama environment). Pin versions for Docker Compose (launcher requires 2.26.1 or newer), Ollama, Open WebUI, Open Terminal, MCPO, SearXNG, MS-SWIFT, EvalScope, OpenLIT.
