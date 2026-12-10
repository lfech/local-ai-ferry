# Agent instructions from system engineering

This checkout packages Local AI Ferry: its Python CLI `loaf` prepares, serves and transfers
Ollama models and Open WebUI with Docker Compose. Start with [README.md](README.md). It can also fine tune models.

## Project life-cycle specification

The human authors are to be considered the system engineer and project manager who decide all relevant architectural decisions.
The main agents are the development team leads and steer the development and verification work.
The subagents are knowledgeable developers who shall lay focus on the following development
goals before any functionality:
- no confusing or misleading CLI -> intuitive design and naming
- correctness and safety of code regarding sensitive offline environments
- reduced complexity and simplicity while keeping full functionality
- understandability of code before ressource effectiveness - if ressources are not central

Assume the markdown files under `docs/specification` to be the design specification.
If a request from the author violates one statement there, please ask how to proceed.
All other files in `docs/` directly are to be updated by the agent.

The author provided specification for the development cycle lays in `docs/specification/todo.md`.

An introduction into the repository can be found at [Reposiory Layout](#repository-layout)

Put all development iteration descriptions into dated entries with newest-first ordering into
`docs/records/development.md`.
`loaf test --badges` records automated suite results in `docs/records/testing.md`.
Record verification scope, findings and follow-up checks in `docs/records/verification.md`.

The development rules are defined in [Development Rules](docs/specification/development.md#development-rules).

Adhere to the [Agent rules](#agent-delegation-claude-code-and-codex). If to the efficiency advantage, ask the user to use a different reasoning effort. But quality as defined above is
always the higher goal.

## Repository Layout
The main root [README.md](/README.md) includes a description of every documentation file.
Special roles and rules are in place for the [Specification](#specification), [Lice-cycle records](#life-cycle-records) and [Issues and Rolutions](#issues--resolutions)

## Specification
Always ask the author before changing anything there.
Only the ToDo [ToDo](docs/specification/development.md) can be automatically cleaned, when the items have been done.

| Topic | Owner |
| --- | --- |
| Software Architecture | [Architecture](docs/specification/architecture.md) |
| Development Process | [Development](docs/specification/development.md) |
| Next Development Cycle's Goals | [ToDo](docs/specification/development.md) |
| Testing | [Verification](docs/specification/testing.md) |

## Life-cycle records
Keep those up to date after a development cycle.

| Topic | Owner |
| --- | --- |
| Development Record | [development record](docs/records/development.md) |
| Verification Record | [verification record](docs/records/verification.md) |
| Test Suite Record | [test run record](docs/records/testing.md) |


# Issues & Resolutions
Work according to [Issue Fixes](docs/specification/development.md#issue-fixing).

| Topic | Owner |
| --- | --- |
| Author decisions | [resolutions](docs/issues/resolutions.md) |
| Developer findings | [issues](docs/issues/issues.md) |

## Agent delegation (Claude Code and Codex)

The main agent is the accountable developer, not the system engineer. Follow docs/specification/development.md for full cycles; keep this routing policy subordinate to AGENTS.md and current specifications. Do not treat tool permission as architectural approval.

- Before a full cycle on a non-main branch, ask the author about merging main; verify an approved merge before proceeding. Reconcile active issues with numbered resolutions, then core ToDo work. Skip optional/future work unless the author explicitly changes scope.
- Delegate focused evidence gathering to `explorer` and version-sensitive upstream/model research to `researcher` when useful. Run independent research in parallel. For small tasks, act directly.
- Delegate bounded implementation to `developer` only with expected behavior, acceptance checks, file ownership and constraints. Never assign overlapping edits; integrate and review the diff yourself. For worktrees, explicitly ensure the base is the intended branch/commit.
- Delegate verification of the integrated diff to `verification`. Select risk-based traceability items from quality-assurance.md and tests from testing.md; proposed QA targets are not blanket authorization for new work. Run the required independent `auditor` after cycle testing in a fresh context. Pass scope, checkout/diff identity and evidence locations, not the implementation agent's conclusions as facts. Resolve or escalate findings, and retest affected behavior before closure. For stronger independence use a separate session or the other provider; do not claim formal independence from same-model review.
- Delegate canonical guide and record updates to `documentation` after results are available; serialize edits to shared records. Maintain development, testing and verification records as specified, and archive if required. Close only verified completed ToDo entries. Report unresolved findings and required author decisions.
- Keep at most 3–4 concurrent workers; no recursive delegation by default. Each assignment names scope, authoritative spec/decision, expected output and allowed write ownership. Use short evidence-based handoffs rather than forwarding full logs. Avoid redundant agents and repeated full-suite runs unless risk or integration changes justify them.
