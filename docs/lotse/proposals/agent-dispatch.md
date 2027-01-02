# Agent dispatch for Lotse and loaf: abstract roles, a team hierarchy, sizing by the work

Status: carried out by the senior system engineer on 2026-12-31 at the author's requests:

1. "Let the system engineer also rewrite the agent dispatch system so that the classical hierarchy of a development
   team is chosen more adequately."
2. "Make the agents abstract agents, with roles that would befit any big engineering project. The specialization of
   e.g. the developer is chosen on task, like backend or frontend developer. The specialist engineers like security
   engineer, junior system engineer get the junior system engineer format. For loaf and lotse."
3. "Always decide whether to use the default agent model or if the task needs a better model or can be handled
   with a weaker model. Quality before efficiency, but efficiency matters also."

The rules are in each repository's AGENTS.md (Lotse: [AGENTS.md](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/AGENTS.md#agent-delegation); loaf: the
`AGENTS.md` of the worktree `/prj/loaf-lotse`, branch `lotse-integration`). This file gives the design, the reasons
and what changed in both repositories. The rules apply to dispatches made after 2026-12-31 15:00 CET; agents that
were already running (developers R and P of the [backend plan](lotse-backend.md)) finish under the rules they were
started with. The loaf main checkout `/prj/loaf` was not touched; bringing the change to `main` is for the authors to
decide.

## 1. Why the old rules no longer fit

- **Fixed and too small budgets.** "4 concurrent, 6 in total" was written for one research topic. The backend plan
  alone needs three developers, documentation, verification and an auditor, with no room for an explorer, a
  researcher or a second round. A fixed total makes the lead skip the independent lines or overload developers.
- **A flat team.** Everybody reported to the main agent, which reviewed every diff and held every design decision.
- **Independence was implicit.** Nothing said that verification, overseer and auditor must not report to the person
  whose work they check, or that they start fresh.
- **Project knowledge in the role prompts.** The prompts carried project facts (`src/shared`, namespaces, audit
  priorities of one project), and loaf had a separate `ui-developer`. Role prompts and project rules drifted between
  the two repositories and the three tool folders (the system engineers were missing in `.kilo` and `.codex`).
- **No model choice.** Every agent ran at its role's fixed model, whatever the task.
- **Machine limits were scattered** (GPU rule in AGENTS.md, docker lock only in the triage plan, nothing on RAM or
  builds), and the shared GPU of the host was not coordinated between the repositories.

## 2. The design

### 2.1 Abstract roles

The role prompts are project-neutral: no project names, paths, commands or tools. They are identical in both
repositories and in `.claude/agents`, `.kilo/agents` and `.codex/agents`; only the front matter (model, effort,
permissions) differs by tool. Eleven roles:

| Role | Kind | In a large engineering organization |
| --- | --- | --- |
| `system-engineer-senior` | staff, advisory format | chief architect |
| `system-engineer-junior` | staff, advisory format | architect |
| `specialist-engineer` | staff, advisory format, **specialty named at dispatch** | security, performance, reliability, release and deployment, UX/UI, data and ML, numerics engineer |
| `tech-lead` | line | tech lead of one area |
| `developer` | line, **specialization named at dispatch** | backend, frontend/UI, systems, ML/numerics, infrastructure, data developer |
| `explorer` | support | code archaeologist, impact analysis |
| `researcher` | support | research engineer |
| `verification` | independent | test engineer |
| `overseer` | independent | quality reviewer |
| `auditor` | independent | auditor |
| `documentation` | service | technical writer |

- **Specialization at dispatch.** There is one `developer`. The dispatcher writes the specialization into the task
  ("developer, specialization frontend/UI"). The prompt has a short generic checklist per specialization (backend,
  frontend/UI, systems and performance, ML and numerics, infrastructure). loaf's former `ui-developer` is the
  `developer` with *frontend/UI*; its checklist moved into that line and into loaf's role rules.
- **Specialists in the advisory format.** `specialist-engineer` uses the format of the junior system engineer: one
  decision with reason, rejected alternatives, risks and verification; never overrule the specification or the
  author; act on its own within that; mark decisions as its own; staff, not line. It adds a review mode (findings by
  severity) and stays in its specialty; what crosses it goes to the system engineers.
- **Project facts in AGENTS.md only.** Each repository's role rules name its specializations, specialties, areas,
  commands, test entry points, audit risk lists, real values to check, and machine limits.

### 2.2 The hierarchy

Author (system engineer and project manager) → team lead (the main agent) → tech leads per area → developers. The
system and specialist engineers are staff beside the team lead. Explorer and researcher are support. Verification,
overseer and auditor are independent lines that report only to the team lead and start from a fresh context.
Documentation is a service line, one writer per record.

| Repository | Areas for tech leads |
| --- | --- |
| Lotse | engine (Rust, CUDA), Python (modules, plugin API, shims, launcher), experiments (specs, run queue, analysis), Luntu/UI (handled in loaf) |
| loaf | CLI and deployment, Luntu (UI, backend, workers), images and packaging, training and research (MS-SWIFT worker, evaluation, Lotse integration) |

The team lead is the tech lead of an area itself while the area has at most one developer. Only the team lead and
a tech lead (within its budget, and only developers, explorers and researchers) start agents; no deeper nesting.
Resume an idle agent for the next package of the same area; spawn new for an independent check, a new area, a
context older than one milestone or a moved tree, or after two failures on the same task.

Escalation: developer → tech lead → team lead → specialist engineer of the specialty, or junior system engineer →
senior system engineer → author. Questions that need a change of the specification or of an author decision (and in
loaf, an upstream image patch) go from the team lead straight to the author.

Rejected: permanent tech leads (stale context); one tech lead for all areas (the old flat team); separate prompts per
specialization (they drift, and the specialization is a property of the task, not of the agent).

### 2.3 Sizing

A **work package** is one deliverable with its own files, an acceptance test written before it starts, and one
area. A milestone or cycle lists its work packages and a spawn budget: by default one developer per package (two
only with disjoint files), the support agents it needs, and the independent lines at its gate. No fixed total per
session. At any moment: ≤ 4 implementing agents (the team lead's review capacity), ≤ 2 support agents, one per
independent line, ≤ 8 alive. The machine limits bind first.

### 2.4 Model tier

Every dispatch states tier and reasoning effort with a one-line reason. Five abstract tiers (frontier, strongest,
default, light, minimal, at the author's request of 2026-12-31); the mapping to model names is kept once, in each
AGENTS.md, so it can be updated in one place.

| Task kind and risk | Tier |
| --- | --- |
| the hardest open questions, cross-component architecture, what the strongest tier could not settle, new algorithms or kernels without a reference | frontier |
| architecture, hard debugging, numerical kernels and gradients, concurrency and data-loss paths, audits, security review | strongest |
| ordinary implementation, verification runs, reviews of a bounded diff | default |
| research summaries, documentation of results, tests from a clear specification, small well-specified changes | light |
| searches, file inventories, mechanical edits, formatting, link checks, log and result summaries | minimal |

An agent that fails or is unsure hands back and the task is redone one tier up, not retried at the same tier.
Repeated mechanical follow-ups move one tier down. Independent lines are never below the tier of the work they
check. Frontier needs a stated reason. The role prompts stay model-neutral; their front matter only gives the usual
tier.

### 2.5 Machine resources

One RTX 4070 Ti SUPER 16 GB, 11 GiB RAM under WSL2, 8 cores, shared by both repositories.

- One GPU job at a time on the host, through `flock /tmp/lotse-gpu.lock` in **both** repositories (loaf's GPU tests and
  trainings included); the team lead keeps the queue.
- Lotse: test containers under `/tmp/lotse-docker.lock` with `--memory 2g`; one `cargo` build with 4 jobs; no
  build beside a training of a model above 4B.
- loaf: a disposable namespace per agent, never the default one; at most two test namespaces at once (Docker's
  address pool); one image build at a time.

### 2.6 Hand-back

At most 30 lines: the result against the acceptance test, evidence (commands, result files or namespaces, key
numbers), changed files, decisions with their owner, open items, the locks and namespaces used and cleaned up. Logs
stay in files.

## 3. Before and after

| Topic | Before | After |
| --- | --- | --- |
| Role prompts | project-flavoured; Lotse 9 (`.claude`) and 7 (`.kilo`, `.codex`); loaf 10 and 8 with `ui-developer` | 11 project-neutral roles, the same text in both repositories and all three tool folders |
| Specialization | separate `ui-developer` in loaf | named at dispatch; one `developer` |
| Specialists | none | `specialist-engineer`, specialty at dispatch, advisory format |
| Levels | author, main agent, subagents | author, team lead, staff (system and specialist engineers), tech leads, developers; support; independent lines; service |
| Who starts agents | only the main agent | the team lead; a tech lead within its budget |
| Budget | 4 at once, 6 in total | per work package; ≤ 4 implementing, ≤ 2 support, 1 per independent line, ≤ 8 alive |
| Model | fixed per role | tier and effort per dispatch, with reason; up on failure, down for mechanical follow-ups |
| Machine | one sentence on GPU and cargo | GPU lock shared by both repositories, docker lock, build and namespace rules |
| Hand-back | "short evidence, not full logs" | the 30-line format |
| Project facts | partly in prompts | only in each AGENTS.md's role rules |

## 4. Files changed

**Lotse (`/prj/lotse`)**

- `AGENTS.md`: two sentences in "Project life-cycle specification"; "Agent delegation" (team, who starts whom,
  sizing, model tier, machine resources, hand-back, escalation) and "Role rules" rewritten, with the specializations,
  specialties, the audit risk list and the values to verify moved in from the prompts. Its first paragraph (still
  naming `lotse-lab`) waits for section 8.4 of the backend plan.
- `.claude/agents/*.md`, `.kilo/agents/*.md`, `.codex/agents/*.toml`: the 11 roles; new `tech-lead` and
  `specialist-engineer` in all three, new `system-engineer-junior` and `system-engineer-senior` in `.kilo` and
  `.codex`.
- `docs/specification/development.md`: workflow steps 3, 5 and 6 (work packages, independent testing and audit), the
  GPU passive rule with the locks, the code placement style rule (it now points to the role rules).
- `docs/proposals/lotse-backend.md`: section 6 refers to these rules instead of "4 at once, 6 in total"; section 8
  notes what is already applied.

**loaf (`/prj/loaf-lotse`, branch `lotse-integration`; `/prj/loaf` untouched)**

- `AGENTS.md`: two sentences in "Project life-cycle specification"; "Agent delegation" and "Role rules" rewritten
  the same way, with loaf's areas, specializations (backend, frontend/UI, infrastructure, ML), specialties (security,
  release, UX/UI, performance, data and ML), its audit risk list, the frontend/UI rules of the former `ui-developer`,
  namespaces and the shared GPU lock.
- `.claude/agents/`, `.kilo/agents/`, `.codex/agents/`: the same 11 roles; `ui-developer` removed from all three.
- `docs/specification/development.md`: workflow steps 3, 6 and 7 (work packages, independent testing and audit).
  `requirements.md` is unchanged.

## 5. Checks and assumptions

- Checked: the three tool folders of each repository hold the same role bodies (generated from one source); every
  `.codex` file parses as TOML; no role prompt names a project, path or tool.
- loaf's `tests.test_documentation`, run in `/prj/loaf-lotse`: 10 of 11 pass. The one failure,
  `test_settings_table_lists_every_setting_with_its_shipped_value`, reports the settings `luntu.lotse` and
  `luntu.lotse_plugins`, which come from other uncommitted work in that worktree, not from these files.
- Assumed: the model names and the Codex effort `xhigh` in the tier table and the new front matter copy the
  strongest settings already used in each folder. Whether `xhigh` is accepted by the Codex version in use was not
  checked.
- `/tmp/lotse-gpu.lock` does not exist yet; `flock` creates it. Jobs already running do not hold it, so the first new
  GPU job waits for the team lead's word that the running one has ended.

These are system engineer decisions within the author's requests; the author can overrule each one.
