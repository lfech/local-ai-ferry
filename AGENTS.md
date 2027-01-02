# Agent instructions from system engineering

This checkout packages Local AI Ferry: its Python CLI `loaf` prepares, serves and transfers
Ollama models and Open WebUI with Docker Compose.
It can also fine tune models with MS-SWIFT and display insight with OpenLIT.

## Project life-cycle specification

The human authors are to be considered the system engineer and project manager who decide all relevant architectural decisions.
The main agent is the accountable team lead and steers the development and verification work.
The subagents fill the roles of the [team](#the-team): architects, specialists, tech leads, developers, and independent lines.

Adhere to the [Agent rules](#agent-delegation). If it helps efficiency, ask the user to use a different reasoning effort.

Assume the markdown files under [Specification](#specification) to be the design and workflow specification.
If a request from the author violates a statement in the specification, ask how to proceed.
Analog to that the files under [Life-cycle records](#life-cycle-records) are the documented records of progress and history.
Issues and author resolution decisions are in [Issues & Resolution](#issues--resolutions)

The main root [README.md](README.md#guides) includes a description of every documentation file.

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
| Security Record | [security record](docs/records/security.md) |


## Issues & Resolutions
Work according to [Issue Fixes](docs/specification/development.md#issue-fixing).

| Topic | Owner |
| --- | --- |
| Author decisions | [resolutions](docs/issues/resolutions.md) |
| Developer findings | [issues](docs/issues/issues.md) |

## Agent delegation

These rules apply to every dispatch made after 2026-12-31 15:00 CET; agents already running finish under the rules
they were started with. Rationale: Lotse's [agent dispatch proposal](docs/lotse/proposals/agent-dispatch.md), which records the same design for both repositories.

### The team

| Level | Role | Decides | Reports to |
| --- | --- | --- | --- |
| 0 | **Authors**: system engineers and project managers | architecture, specification, upstream image patches, release, resolutions | — |
| staff | `system-engineer-senior`, `system-engineer-junior`: architects | what the specification and the authors' decisions leave open, marked "system engineer decision" | the team lead |
| staff | `specialist-engineer`, specialty named at dispatch | the same, within its specialty; reviews in it | the team lead |
| 1 | **Team lead** (the main agent), one per session; accountable | work packages, file ownership, order, namespaces and the machine queue, integration, which agent works on what; small tasks itself | the authors |
| 2 | `tech-lead`, one per area and milestone (optional) | the breakdown of its work packages and the code-level design within its area | the team lead |
| 3 | `developer`, specialization named at dispatch | implementation within its files | its tech lead, else the team lead |
| support | `explorer`, `researcher` | nothing; evidence only | whoever dispatched them |
| independent | `verification`, `overseer`, `auditor` | nothing; findings and a go/no-go | the team lead, never the tech lead or developer whose work they check |
| service | `documentation` (technical writer) | wording of guides and records, one writer per record | the team lead |

The role prompts in `.claude/agents`, `.kilo/agents` and `.codex/agents` are project-neutral and the same in loaf and
Lotse; keep the three folders in step. The dispatcher names the developer's **specialization** and the
specialist's **specialty** in the task; what they mean here is in the [role rules](#role-rules). The former
`ui-developer` is the `developer` with the specialization *frontend/UI*.

Areas for tech leads: **CLI and deployment** (`python-package/src/loaf/`, compose files, install channels),
**Luntu** (`python-package/src/loaf/data/docker/luntu/`: UI, backend, workers), **images and packaging**
(`python-package/src/loaf/data/docker/`, Debian, wheel, standalone), **training and research** (the MS-SWIFT worker,
evaluation, the Lotse integration). The team lead is the tech lead of an area itself while the area has at most one
developer.

### Who may start whom

- The team lead starts any role. A `tech-lead` may start `developer`, `explorer` and `researcher` for its own work
  packages, within the budget the team lead gave it. No other role starts agents. No deeper nesting.
- Verification, overseer and auditor always start fresh, from the team lead, so that they share no context with the
  work they check.
- **Resume, do not respawn**, when the same agent continues in the same area on the next work package and is idle.
  **Spawn new** when an independent check is due, the area changes, the agent's context is more than one milestone
  old or the tree moved under it, or it failed the same task twice.

### Sizing

A **work package** is one deliverable with its own files, an acceptance test written before it starts, and one
area. The plan of a cycle lists its work packages and a spawn budget: by default one developer per work package
(two only with disjoint files), the support agents it needs, and the independent lines at its gate. There is no
fixed total per session.

Limits at any moment: at most 4 implementing agents (developers and tech leads; the team lead's review capacity),
at most 2 support agents, one agent of each independent line, 8 agents alive in all. The machine limits below
bind before these numbers.

### Model tier

Quality before efficiency, but efficiency matters too. Every dispatch states the **tier** and the **reasoning
effort** with a one-line reason ("strongest, high: new numerical kernel"). A role's front matter is only its usual
tier; the dispatch overrides it when the task needs more or less. Five tiers, from the most capable down:

| Task kind and risk | Tier | Effort |
| --- | --- | --- |
| the hardest open questions: system architecture across components, problems a strongest-tier agent could not settle, new algorithms or kernels with no reference to check against | frontier | high to max |
| architecture and specification questions, hard debugging, numerical kernels and gradients, concurrency and data-loss paths, audits, security review | strongest | high or above |
| ordinary implementation, verification runs, reviews of a bounded diff | default | medium to high |
| research summaries, documentation of results, test writing from a clear specification, well-specified small changes | light | low to high |
| searches, file inventories, mechanical edits, formatting, link checks, log and result summaries | minimal | low to medium |

- **Up, not again.** An agent that fails its acceptance test or reports that it is unsure hands back, and the task
  is redone one tier up. It is not retried at the same tier.
- **Down when it is mechanical.** When follow-ups of a task have become mechanical (the same edit in more places,
  re-running a known check), the next dispatch moves one tier down.
- Independent lines (verification, overseer, auditor) are never below the tier of the work they check.
- Frontier is the costliest tier: use it only where the strongest tier is known or expected to fall short, and say
  why in the dispatch.

Current mapping, the only place where model names are kept. Where a tool has fewer models than tiers, two tiers
share a model and differ in effort.

| Tier | Claude Code | Kilo | Codex |
| --- | --- | --- | --- |
| frontier | `claude-opus-5-6` (xhigh, max) | `deepseek-v4.1-flash-1214`, variant high | `gpt-6.2-astra` (xhigh) |
| strongest | `claude-opus-5-6` (high) | `deepseek-v4.1-flash-1214`, variant high | `gpt-6.2-astra` (high) |
| default | `claude-opus-5-5` (medium, high) | `deepseek-v4.1-flash-1214`, variant medium | `gpt-6.2-sol` (medium, high) |
| light | `claude-sonnet-5-6` (low to high) | `deepseek-v4.1-flash-1017`, variant medium | `gpt-6-luna` (medium) |
| minimal | `claude-haiku-5-5` (low, medium) | `deepseek-v4.1-flash-1017`, variant low | `gpt-6-luna` (low) |

### Machine resources

- **Namespaces**: every agent that starts containers uses a disposable namespace of its own (`--namespace NAME`),
  never the default one; concurrent namespaces can exhaust Docker's address pool, so at most two test namespaces
  run at once.
- **GPU**: one GPU job at a time (GPU tests, training, model serving for a test). On the development host it runs
  through `flock /tmp/lotse-gpu.lock <command>`, the host's one GPU lock, shared with Lotse; the team lead keeps the
  queue. No VRAM or GPU limit given by the authors is exceeded.
- **Builds**: one image build (`loaf build`) at a time; never beside a GPU training on a host with less than 16 GiB
  RAM.
- Read-only work (explorer, researcher, reviews) needs no lock.

### Hand-back

Every agent ends with at most 30 lines: the result against its acceptance test (pass, fail or blocked), the
evidence (commands, namespaces, result files, the key numbers), changed files, decisions taken (marked as whose),
open items and blockers, and the locks and namespaces it used and cleaned up. Logs stay in files; hand over their
paths.

### Escalation

Developer → tech lead → team lead → `specialist-engineer` of the specialty, or `system-engineer-junior` →
`system-engineer-senior` → authors. A question that needs a change of the specification, an upstream image patch
or a change of an author decision goes from the team lead straight to the authors.

Tool permissions are no architectural approval.

## Role rules
Repository-specific rules for the generic role prompts in `.claude/agents`, `.kilo/agents` and `.codex/agents`. General rules (backward compatibility, regex patching, upstream image patches, default namespace, clean-up) are in [Passive Rules](docs/specification/development.md#passive-rules); requirement ids are in [Requirements](docs/specification/requirements.md).
The venv is `data/.venv`. Fast test: `cd python-package && ../data/.venv/bin/python -m unittest -bv tests.<module>` (tests of a part beyond the host skip and name their `loaf test` command). Test only with `--namespace NAME` of your own. The main checkout is `/prj/loaf` (branch `main`); the `lotse-integration` worktree `/prj/loaf-lotse` is merged into it since v0.18.0. Lotse, the training modules, is vendored in `python-package/src/loaf/data/lotse` (`scripts/vendor-lotse.py`); its data stays in `/prj/lotse/data`.

- **Specializations** of `developer` here: *backend* (CLI, settings, store, Luntu's backend and workers), *frontend/UI* (Luntu's web UI, its mocks and browser walks), *infrastructure* (compose files, images, Debian, wheel and standalone channels), *ML* (training, evaluation and export workers).
- **Specialties** of `specialist-engineer` here: *security* (archives, credentials, accounts, egress, mounted code), *release* (install channels, package locks, image pins), *UX/UI* (workflows and layouts of Luntu and the CLI), *performance* (GPU and VRAM use, start-up), *data and ML* (training and evaluation correctness).
- **tech-lead**: hand each developer its files, acceptance test and namespace; review its diff before you hand back; keep the area's test modules registered and green.
- **developer**: read requirements.md, development.md, todo.md, the matching docs/issues/issues.md item and its resolution. Keep the checkout, standalone, wheel and Debian channels, the settings database seeded from the packaged `luntu.ini`, the data folder of each deployment (CFG-9) and the CPU/GPU paths consistent. Keep the per-directory OS lock (LCH-1), namespace separation, validate-before-mutate, rollback and data/credential protection. Set values through environment, configuration or database; upstream image patches need the authors' approval; do not rely on version-changeable upstream behavior. Register new test modules in `python-package/src/loaf/testgroups.py`. CLI options are documented only in `docs/loaf/cli-help.md`. *frontend/UI*: keep the backend/CLI contract, update mocks and browser walk steps with the UI, use disposable namespaces or mocks only, and put a significant redesign into a proposal file (for example `luntu-changes.md`) instead of the UI.
- **verification**: read testing.md, the matching architecture and `docs/records/quality-assurance.md` sections, and the latest entries of `docs/records/verification.md` and `docs/records/testing.md`. Baseline `source data/.venv/bin/activate && loaf test` (at most 0.5 s a test, no Docker; VER-3), then targeted cases by name (`loaf test test_MODULE.CLASS`); `loaf test --check-deps` lists each part's prerequisites and `--dry-run` the selection. Optional parts are words: `slow`, `docker`, `network`, `cpu`, `gpu`, `browser`, `power-loss`, or `all` (`loaf test all -power-loss`); they need built images (`loaf build`), `nvidia-smi` for GPU, internet for `network` and `browser`, QEMU for `power-loss`. Group words (`config`, … `workflow`) narrow the selection; `--max-runtime`, `--max-total-runtime` filter it by runtime. Real state to check: persisted data, resource identities, rollback, access isolation, offline behavior; keep mocked evidence apart from real, hardware and disconnected-host evidence. Debian package checks run on Debian 12 and 13. `loaf test PART … --badges` only when assigned; it takes whole parts and rewrites `docs/records/testing.md` (a group × part table), the part's badge in `docs/badges/` and the README badge links.
- **documentation**: CLI options live only in `docs/loaf/cli-help.md`, other topics in the guide the README.md guide table maps them to. After guide changes run `cd python-package && ../data/.venv/bin/python -m unittest tests.test_documentation`. Record headings `## YYYY-MM-DD HH:MM CET — Title` (verification: scope, environment, expected, observed, skips, timestamp with timezone). `docs/records/testing.md` is written only by `loaf test --badges`; `docs/proposals/done/llm-research/author-test.md` results are the author's. Keep issue headings such as "### Problems to resolve (do not remove header)". Remove a todo.md entry only after verified completion and parent confirmation. Keep records at 500 to 1000 lines; above 1000 move the oldest entries unchanged into `yyyymmdd-<record>.md` in `docs/records/archive.tar.gz`.
- **auditor**: follow the audit prompt in [development.md](docs/specification/development.md#audit); use `docs/records/quality-assurance.md` as risk backlog; never test in the default namespace. Audit risks first: data loss; restore atomicity and rollback; archive trust (traversal, links, special files, manifests); credential exposure; privilege and account boundaries; unauthorized egress; deployment interference; upstream coupling; interface correctness.
- **overseer**: constraints to verify: disposable namespaces or mocks, default namespace untouched, no GPU/VRAM limit violations. Significant UI redesigns go to a proposal file (for example `luntu-changes.md`) instead of the UI.
- **system-engineer-junior**, **system-engineer-senior**, **specialist-engineer**: they decide only what the [Specification](#specification) and the [author decisions](docs/issues/resolutions.md) leave open, and act on their own within that. Changing the specification and patching upstream images still need the authors. The team lead notes their decisions in the development record as "system engineer decision" (or "security engineer decision", and so on) and reports them to the authors.
- **explorer**: entry points `cli.py` (main parses, validates, plans, dispatches; plan computes service flags), `config.py` (settings and their defaults), `store.py` and `luntu.py` (settings database through Luntu), packaged files in `python-package/src/loaf/data/` (compose*.yml, docker/); tests under `python-package/tests`, groups in `testgroups.py`. Flag Docker namespace, project OS lock, install channel (checkout, standalone, wheel, Debian), offline/online, CPU/GPU; cite ids such as CFG-1, LCH-1.
- **researcher**: read docs/loaf/architecture.md, todo.md and `docs/issues/dependencies.md` (D-numbered inventory, e.g. D21 Ollama environment). Pin versions for Docker Compose (launcher requires 2.26.1 or newer), Ollama, Open WebUI, Open Terminal, MCPO, SearXNG, MS-SWIFT, EvalScope, OpenLIT.
