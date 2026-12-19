# Luntu: research web UI

Evaluated 2026-12-17 · decided 2026-12-18 · [Hub](README.md) · [Knowledge-base evaluation](knowledge.md) ·
[Pilot to-do](pilot.md) · [Requirements](../../specification/requirements.md) · [Research to-do](todo.md)

Luntu, the Loaf Unified Training UI, is loaf's research web UI. Researchers sign in, keep projects, add datasets, start
training steps, follow the runs and release a checkpoint. Luntu runs MS-SWIFT as a command-line tool, through a runner
that starts only typed jobs from fixed templates. The author decided on 2026-12-18 to integrate Luntu into loaf and to use
MS-SWIFT only as a command-line tool. The first version is [M0](#m0--first-version); its shared interfaces are the
[implementation contract](#implementation-contract-for-m0), and the decisions are in
[author decisions of 2026-12-18](#author-decisions-of-2026-12-18).

This document holds the evaluation behind that design (sections 1 to 11), the M0 scope and user interface, and the
decisions and their status. Evidence marks are defined in the [hub](README.md#evidence-marks).

The goal behind Luntu: turn raw project data into a chat model that Open WebUI users can use. Luntu:

- picks the right converter for each kind of file (later phase);
- builds pre-training (PT) data with Docling and Data-Juicer (later phase);
- builds SFT data with Ollama or a better-suited engine (later phase);
- exposes as many settings as possible behind sensible defaults;
- reaches the other containers only through a safe path.

Each audience gets one application:

| Audience | Application |
| --- | --- |
| Users | Open WebUI |
| Administrators | OpenLIT |
| Researchers | Luntu |

## Contents

1. [Summary](#1-summary)
2. [The goal and the three applications](#2-the-goal-and-the-three-applications)
3. [Deep check of the baseline](#3-deep-check-of-the-baseline)
4. [Prior art](#4-prior-art)
5. [Safe access to the other containers](#5-safe-access-to-the-other-containers)
6. [Functional design](#6-functional-design)
7. [Threat model](#7-threat-model)
8. [Options, effort and phases](#8-options-effort-and-phases)
9. [Requirement changes](#9-requirement-changes)
10. [Decisions for the author](#10-decisions-for-the-author)
11. [Sources](#11-sources)

M0 part: [M0 — first version](#m0--first-version) · [Author decisions of 2026-12-18](#author-decisions-of-2026-12-18) · [Implementation contract for M0](#implementation-contract-for-m0)

## 1. Summary

**Verdict.** Luntu is feasible and fills a gap that no open-source project covers. It is a larger product than loaf
had before, and it changed three standing decisions. The author has now taken those decisions again, and M0 is the
first version. Later phases follow only as the author decides ([§8](#8-options-effort-and-phases)).

- **Nothing to adopt.** No maintained open-source project covers the whole chain offline with multi-user sign-in:
  convert, curate, generate, train, evaluate and export [P].
  - The nearest ones are Unsloth Studio, which is AGPL, and Transformer Lab, which was archived on 2026-12-13.
  - The building blocks exist and can be pinned: Docling, Data-Juicer, EvalScope, and MS-SWIFT's `pt`, `sft`,
    `infer`, `sample` and `export` commands.
  - Loaf's own `research export`, `measure` and `list` are reused ([§4](#4-prior-art)).
- **Standing decisions that Luntu changes** ([§3.2](#32-decisions-and-proposals-the-goal-touches)).
  - Decision 6 (2026-12-10) removed the research controller and its job layer. Luntu's runner is the new job layer:
    a queue, typed jobs and a key.
  - RES-2 now lets Luntu launch MS-SWIFT's command line with generated configurations. Loaf still adds no training code.
  - P2.3 asked for a recipe catalog and no general-purpose workbench by default. M0 goes beyond that: recipes are the
    default, and every setting is one click away.
- **Safe access.** Luntu gets no Docker socket, no route out, and read-only access to the raw data.
  - A small job runner owned by loaf holds the socket. It is built like the terminal provisioner, which already
    holds the socket.
  - It accepts only typed job requests and starts throw-away workers from fixed templates.
  - Workers get no network, a read-only root filesystem and no capabilities: the same flags `training.py` uses [L].
  - Releasing a model to chat stays a loaf administrator action through the CLI. Access grants stay with the Open
    WebUI administrator ([§5](#5-safe-access-to-the-other-containers), [§6.7](#67-accounts-roles-and-release)).
- **SFT engine (later phase).** For bulk generation, the teacher model runs through MS-SWIFT's batch inference
  (`swift infer --infer_backend vllm`).
  - It runs in a throw-away `loaf/swift` worker without network, on a safetensors teacher from the research store.
  - In Red Hat's benchmark, vLLM peaked at 793 tokens/s and Ollama at 41 [P]. Loaf configures no Ollama
    parallelism [L].
  - This adds no engine: vLLM is already MS-SWIFT's backend in the worker, and no chat server is added (NET-2, MOD-1).
  - Ollama over `research-llm` serves small runs and GGUF-only teachers ([§6.4](#64-generating-sft-data)).
- **Settings.** The advanced forms are generated from the pinned upstream schemas. Recipes with validated defaults come
  first; the raw configuration stays editable and exportable.
  - MS-SWIFT 4.6.2's `pt` and `sft` argument classes have 336 fields each [L]. Docling's PDF pipeline options have 41 [L].
  - The upstream training UIs wire about a third of their fields by hand [P].
  - Fields that import code are refused: `external_plugins`, `custom_register_path`, `trust_remote_plugins`.
  - So are fields that reach outside: `push_to_hub`, and Docling's `enable_remote_services`
    ([§6.5](#65-settings-defaults-first-everything-reachable)).
- **OpenLIT stays an insight dashboard.** It shows chat traces and nothing else (INS-1). Administration stays in the
  loaf CLI and the Open WebUI admin panel. Luntu keeps its own job ledger ([§6.9](#69-monitoring-and-the-role-of-openlit)).
- **Knowledge bases from the same text (later phase).** Open WebUI 0.13.4 can read an external pgvector table as a
  knowledge base, with access granted per connection [L]. Luntu can index the converted Markdown there.
- **Effort.**
  - The full Luntu takes about 130–205 person-days, plus 2–5 days per upstream upgrade cycle [E].
  - Order of the later phases: the data studio (inventory, routing, conversion, cleaning, SFT generation, expert
    review), then the recipe launcher with the GPU lease, then release requests and reports ([§8](#8-options-effort-and-phases)).
- **Configuration check.** The shipped configuration enables the research UI and sets `online = true`. That differs from
  RUI-5's default and from the configuration guide's values; the documentation test follows the shipped value
  ([§3.5](#35-inconsistencies-found-in-the-repository), I1).

## 2. The goal and the three applications

| Role | Application | Role with Luntu |
| --- | --- | --- |
| Open WebUI user | Open WebUI | Chats with released chat models. Can also search the knowledge bases that Luntu indexes, where access is granted (later phase) |
| Open WebUI administrator | Open WebUI admin panel | Accounts, groups and model access (WUI-3). Also connects Luntu's knowledge collections and grants access to them (later phase) |
| OpenLIT administrator | OpenLIT | Chat traces and dashboards (INS-1) |
| loaf administrator | `loaf` CLI | Deployment, models, exports, the accounts of every application. Also Luntu's accounts and roles, its raw data folders and GPU settings. Carries out releases |
| Researcher | Luntu | Projects, datasets, typed training jobs. No command execution |
| Reviewer (later phase) | Luntu | The review queue: accepts, edits or rejects generated examples |
| Data owner (later phase) | Luntu | The quarantine: decides on files with markings, personal data or third-party licences |

"OpenLIT for administrators" holds only for insight:

- OpenLIT cannot manage accounts, models, releases or jobs.
- Its own accounts see raw chat traces (INS-3).
- The actions Luntu needs belong to the loaf administrator and the Open WebUI administrator: creating accounts,
  setting data folders, releasing a model, granting access.
- The place to watch research jobs is Luntu's job ledger ([§6.9](#69-monitoring-and-the-role-of-openlit)).

## 3. Deep check of the baseline

### 3.1 Requirements against Luntu

Every requirement group of the [specification](../../specification/requirements.md), checked against Luntu.
The last column says whether the specification already carries the change ([§9](#9-requirement-changes) has the wording).

| Requirements | Luntu's position | Change |
| --- | --- | --- |
| §1 roles | Researchers work in Luntu. Reviewer and data owner are roles of later phases | Applied (researchers); later phases proposed |
| SYS-1, SYS-2 | Offline after preparation. Docling's models, Data-Juicer's resources and the tool binaries are staged on the connected host. Data-Juicer installs missing packages at run time [P], which must fail closed | Keep; download parts for later phases |
| SYS-3, GEN-6, IMG-1 to IMG-3 | Pinned bases and packages. New images: `loaf/luntu`; later `loaf/convert` and `loaf/datajuicer`; pinned converter models | IMG-3 list: with the M0 implementation |
| SYS-4 | Every deployment change goes through the CLI. Jobs are not deployment changes; a release is | Keep: releases stay in the CLI |
| SYS-5, RES-1 | Optional services are off unless enabled. Luntu is off unless `[research.ui]` says otherwise | Keep; the shipped values are open ([§3.5](#35-inconsistencies-found-in-the-repository)) |
| SYS-6 | Least privilege. The runner holds the Docker socket, like the terminal provisioner | Keep. The runner is the second socket holder |
| SYS-7 | Thin glue, no reimplementation. Luntu drives pinned upstream tools only through their command lines and configuration files | Applied 2026-12-18 |
| GEN-2 | The launcher uses only the standard library. Luntu and the runner run in images | Keep |
| GEN-5 | No upstream patches. Luntu writes configurations and calls CLIs | Keep |
| CFG-1 to CFG-7 | Settings layers and the secrets list. Luntu reads `[research.ui]`; its accounts, the signing key and the runner key are secrets | CFG-7: with the M0 implementation |
| LCH-1, LCH-6 | A lock across Compose transitions; local images only. The runner starts workers with `--pull never` and never runs Compose | Keep |
| SRV-1, SRV-4 | Profiles; every name starts with the namespace. Luntu, its gate and the runner join profile `research`. Workers are named `NAMESPACE-job-ID` | SRV-1: with the M0 implementation |
| NET-1 to NET-5 | Only Open WebUI is published. Luntu's gate listens on loopback; an internal network connects Luntu and the runner; workers have no network. Open WebUI reaches a pgvector database if G5 chooses one, which is no model server (NET-2) | Applied for the research networks |
| OLL-1, OLL-2 | Context length and startup wait. GPU admission reads Ollama's resident models (`/api/ps`). Loaf sets no `OLLAMA_KEEP_ALIVE`, `OLLAMA_MAX_LOADED_MODELS` or `OLLAMA_NUM_PARALLEL` [L] | Optional new settings (later phase) |
| WUI-3, WUI-6 | Model access control on. Knowledge connections and grants stay with the Open WebUI administrator. `VECTOR_DB` and `PGVECTOR_DB_URL` are environment-only and need a Compose change | Keep; G5 decides |
| MOD-1 to MOD-7 | Two stores, each with one format and engine. Teachers are research models (safetensors); embedding models are chat models (GGUF) | Keep. Promoting a CPT checkpoint into the research store is gap G4 |
| TRM, MCP-1, WEB-1 | Chat tools. Luntu does not use them | Keep |
| INS-1 to INS-4 | Chat traces only. Luntu's metrics stay in Luntu | Keep ([decision 7](#10-decisions-for-the-author)) |
| RES-2 | MS-SWIFT owns training and checkpoint evaluation. Luntu launches `swift pt` and `sft` with generated configurations. Loaf adds no training commands; `loaf research measure` stays | Applied 2026-12-18 |
| RES-3 | The runner gives each assigned GPU to one training job at a time and never unloads chat models | Applied 2026-12-18 |
| RES-4 | Worker variants. QLoRA needs bitsandbytes (G3). The converter and Data-Juicer images are separate | Later phase |
| RUI-1 to RUI-14 | The gate pattern serves Luntu and passes the account on. Luntu's jobs are typed and run under its lease and ledger | Applied 2026-12-18 ([§9](#9-requirement-changes)) |
| EXP-1 | Export takes checkpoints below `ui/`. Luntu writes its runs below `ui/luntu/`, so they stay exportable | Keep |
| EXP-7, EXP-8 | Measurement through Ollama. Luntu's evaluation files must lie in `config/research/datasets/`, which Luntu cannot write | EXP-7 for frozen Luntu datasets: later phase |
| REL-1 to REL-3 | Measured and granted before users see it; chats never become datasets. Luntu never reads chats | REL-1 names the release request: later phase |
| BAK-4, RST-5 | Archive types. Luntu's ledger, datasets and runs are carried by `models-training`, `research-datasets` and `luntu` | With the M0 implementation |
| PKG-4 | Licence guide. Docling (MIT), Data-Juicer (Apache-2.0), LibreOffice (MPL-2.0), KiCad (GPL-3.0), GHDL (GPL-2.0), gitleaks (MIT) | Notice index: later phases |
| VER-1, VER-2 | Tests in their own namespaces; records. Browser tests for Luntu; the Playwright image exists | Keep |

### 3.2 Decisions and proposals the goal touches

| Decision or item | Current position |
| --- | --- |
| Decision 6, 2026-12-10 ([record](../../records/development.md)) | Removed the research controller, its key and experiments. Luntu's runner is the job layer that the to-do asked for; the author approved it on 2026-12-18 |
| MS-SWIFT owns research (RES-2) | Training runs in Luntu through MS-SWIFT's command line; `loaf research train`, `evaluate` and `compare` are gone |
| Ollama is the only chat engine, 2026-12-10 | Unchanged. vLLM runs only as MS-SWIFT batch inference in a throw-away worker, and serves nothing |
| Application-local accounts, 2026-12-10; [login service rejected](../rejected/login-service.md) | Unchanged. Luntu keeps its accounts in its gate |
| [P0.3](todo.md#p03--prove-the-privacy-boundary) | Consent for learning and redaction before a training export. The runner is the execution boundary; redaction is a pipeline stage (later phase) |
| [P0.4](todo.md#p04--organizational-groups-and-resource-acls) | Projects are private by default. Sharing waits for P0.4 |
| P2.1 | Ledger of submissions, arguments, versions, hardware, seeds, splits and hashes; the GPU lease. Implemented in M0 (the runs and the lease); the manifest is RUI-14 |
| [P2.2](todo.md#p22--research-execution-and-webui-isolation) | Ordinary researchers use Luntu's recipes through the managed job API. Quotas apply to every job |
| [P2.3](todo.md#p23--research-recipe-catalog-and-no-code-usability) | Recipes are the default; the full settings are one click away and marked as unqualified where the recipe has not qualified them |
| [P2.4](todo.md#p24--candidate-workflow-and-release-gate) | Release gate: the researcher submits, an administrator approves, preferably different people (later phase) |
| [P2.5](todo.md#p25--researcher-facing-comparison-and-experiment-reporting) | Owner-scoped comparison and reports that work without OpenLIT (later phase) |
| [D23](../../issues/dependencies.md#d23-ms-swift-command-line) | MS-SWIFT's command line and its argument schema, which Luntu's runner depends on |

### 3.3 Existing tools

| Tool | Use in Luntu | Fit |
| --- | --- | --- |
| Ollama 0.40.18 | Embeddings for the knowledge index; generation for small runs; measurement | Good for small runs. Defaults: one parallel request, up to three resident models, kept 5 minutes after use; loaf changes none of them [P, L] |
| Open WebUI 0.13.4 slim | The users' application; knowledge search | Has external knowledge connections for pgvector, Qdrant, Milvus and OpenAI-compatible vector stores, with access per connection. Queries are embedded by Open WebUI itself. psycopg 3.3.4 and pgvector 0.4.2 are in the image [L] |
| OpenLIT | Chat insight | No job metrics, no administration |
| MS-SWIFT 4.6.2 command line | `pt`, `sft`, `infer`, `sample`, `export`; a YAML or JSON configuration as first argument [P] | The engine for training and batch teacher inference |
| MS-SWIFT's own web UI | Not shipped by loaf | Upstream feature with `pt` and `sft` train stages [L]; runs commands by design (D23). Not part of loaf |
| `research-ui-gate` | Sign-in for Luntu | scrypt accounts, 12-hour cookie, four sign-ins at a time. Streams responses and refuses WebSockets [L] |
| `training.py` worker flags | The runner's template | `--rm --pull never --network X --user U --read-only --cap-drop ALL --security-opt no-new-privileges:true --tmpfs /tmp` ([training.py:91](../../../python-package/src/loaf/training.py)) [L] |
| `loaf research export`, `measure`, `list`, `keep` | Release and measurement | Export stops and restarts chat serving (I12), so it stays with the administrator |
| Terminal provisioner | Pattern for the runner | Loaf's own service (1,592 lines) that holds the Docker socket. It creates containers with a fixed host configuration for authenticated requests [L] |
| EvalScope in the worker | Measurement through Ollama | Offline; BLEU, Rouge and accuracy (RUI-7) |
| Docling 2.159.1, docling-serve 1.43.0 | Converter (later phase) | Options are pydantic models with a JSON schema [L]. docling-serve has an async API and an API key [P]. The CLI in a throw-away worker needs no service |
| Data-Juicer 1.6.4 | Cleaning, deduplication, LLM filters, QA generation (later phase) | Needs its own image, because its pins conflict with `loaf/swift`. Installs packages at run time. Its `service.py` has no authentication [P] |
| `kicad-cli`, GHDL, gitleaks | Special routes (later phase) | See [§3.4](#34-assumptions-re-checked) |
| Open Terminal, MCPO, SearXNG | — | Not used. Their networks stay closed to Luntu |

### 3.4 Assumptions re-checked

Checks of the facts that shape the design. The first table comes from the source of the pinned images and the
repository; the second from research on prior art.

| Assumption | Check | Result |
| --- | --- | --- |
| The MS-SWIFT UI's defaults are good for training (to-do S3.8) | UI defaults [L] | `max_length` is 1,024 and truncation is `delete`, so retrieval-style examples of about 2,500 tokens would be dropped silently. Luntu's preflight counts such rows ([§6.5](#65-settings-defaults-first-everything-reachable)) |
| Ollama runs the teacher with `OLLAMA_NUM_PARALLEL` 4–8 | `compose.yml`, CFG-2 [L] | Loaf has no such setting, and the teacher shares the chat GPU. Gap G10 |
| Train and held-out splits are enough | P2.4 | A validation split is needed for checkpoint evaluation; the held-out split is only for the final comparison. Luntu makes both |
| Open WebUI's knowledge settings can be set in the admin panel | Open WebUI source [L] | `VECTOR_DB`, `PGVECTOR_DB_URL` and `ENABLE_KB_EXEC` are environment-only. Loaf's Compose file fixes the environment |
| Restricted tables through MCPO; groups through knowledge grants | P0.3, P0.4, MCPO setup | MCPO tools are shared by every account. Group enforcement is unqualified until P0.4 |
| Move datasets with `loaf export` | BAK-4, `transfer.py` [L] | No archive type carries `sources_dir` or replay slices. Luntu's `research-datasets` type carries processed datasets |
| Requirement references in the gap table | Specification | "Only model server" is NET-2. G5 also touches NET-2, BAK-4/RST-5 and WUI-1; G7 touches RES-2; cloud GPUs touch SYS-2 |

From the research for this evaluation:

| Assumption | Check | Result |
| --- | --- | --- |
| A web application can start containers safely through a socket proxy | OWASP, Docker documentation, proxy projects [P] | Endpoint-level proxies such as Tecnativa's cannot restrict mounts, privileges or images. Body-aware proxies are young (sockguard: 21 stars). Docker's authorization plugins see the JSON body, but OPA's plugin fails open without a policy and needs TLS client certificates |
| Ollama is enough for SFT generation | Red Hat benchmark, A100 with an 8B model [P] | For tens of thousands of examples, no: 41 against 793 tokens/s at peak, P99 latency 673 against 80 ms |
| vLLM can use the GGUF chat models as teachers | vLLM documentation [P] | GGUF in vLLM is "highly experimental and under-optimized". Use a safetensors teacher (BF16, AWQ or FP8) from the research store, which MOD-3 already allows |
| The upstream UIs expose every setting | Field counts in MS-SWIFT 4.6.2 and LLaMA-Factory [P] | About a third. The rest goes through free-text fields (`more_params`, `extra_args`) |

Experiments [X] on conversion and generation are not recorded in this document yet.

### 3.5 Inconsistencies found in the repository

| # | Finding | Evidence | Status and resolution |
| --- | --- | --- | --- |
| I1 | The shipped configuration enables research training, the research UI and `online = true` | `config/config.ini` in the `[research.training]` and `[research.ui]` sections. The packaged defaults are a symlink to this file (`python-package/src/loaf/data/config/config.ini`). RUI-5 says "(default `false`)", and `docs/configuration.md` shows the shipped values | Open ([§10](#10-decisions-for-the-author), item 8). The author's decision 4 says `online` defaults to `false` |
| I2 | SYS-5 says every optional service is off by default. The terminal server, MCPO, web search and both insight services ship with `enabled = true` | `docs/configuration.md` service settings | Open ([§10](#10-decisions-for-the-author), item 8): reword SYS-5, or ship them off |
| I3 | Launcher logs are tracked in the repository | `config/dist/logs/docker-rm.log` and `docker-rm.timings.json` | Open: remove them and ignore `config/dist/logs/` |
| I4 | The `knowledge-adaptation` recipe is SFT + QLoRA, but the worker has no bitsandbytes [L] | [to-do P2.3](todo.md#p23--research-recipe-catalog-and-no-code-usability), [G3](knowledge.md#12-gaps-in-loaf-and-decisions-for-the-author) | Open: add bitsandbytes (G3), or make the recipe LoRA |
| I5 | GPU sharing was left to the operators | RES-3, P2.1 | Resolved in design: Luntu's lease ([§6.6](#66-gpu-and-cpu-sharing)) and RES-3 |
| I6 | Any container on `research-llm` can create, pull or delete chat models through Ollama's unauthenticated API | RUI-6, RUI-8 | Accepted for trusted operators. Luntu's workers join that network only for measurement jobs that run fixed code |
| I7 | REL-1 is unchecked, and nothing records the administrator's approval | Requirements | Later phase: Luntu's release request record (LUN-12) |

## 4. Prior art

| Project (version, date) | Covers | Accounts | Licence | State | Fit for loaf |
| --- | --- | --- | --- | --- | --- |
| MS-SWIFT (4.6.2, 2026-12-07) | Train (`pt`, `sft`), RLHF, GRPO, inference, export, evaluation, sampling. No conversion, curation or generation. Its web UI has no accounts and warns about remote code execution | None in its web UI | Apache-2.0 | 34 releases in 2026; `5.0.0.dev1` on PyPI | The command line is loaf's training engine |
| LLaMA-Factory LlamaBoard (0.9.5) | Train (SFT, PT, RM, PPO, DPO, KTO), evaluate, chat, export | None | Apache-2.0 | Very active | A second training framework next to MS-SWIFT |
| Transformer Lab (0.40.1) | Most of training and evaluation, plugins | "Teams" edition | AGPL-3.0 | **Archived 2026-12-13** | No |
| H2O LLM Studio (1.15.6) | Dataset import, SFT, DPO, chat, export to the Hub | Single user | Apache-2.0 | Active | Its schema-driven settings are the model to copy |
| Unsloth Studio (2026.12.10) | Data recipes from documents, training, GGUF export, chat | LAN access, own backend | Core Apache-2.0; **Studio AGPL-3.0** | Daily releases | Would replace MS-SWIFT; AGPL |
| Kiln (1.3.1) | Synthetic data, evaluations, RAG | Git sync | **Desktop app under an EULA** | Active | Training only in clouds |
| Easy Dataset (1.7.3) | Documents to chunks, QA, export, LLaMA-Factory config | None known | **AGPL-3.0** | No commit for 7 months | No |
| Oumi (0.10.1), Axolotl (0.22.0) | Synthesis, training, evaluation by CLI and YAML; Axolotl prints a JSON schema | — | Apache-2.0 | Active | Second frameworks; no UI |
| AutoTrain Advanced (0.8.36) | Training UI | None | Apache-2.0 | "No longer maintained" | No |
| Data-Juicer (1.6.4) | 200+ operators, YAML recipes, LLM operators | `service.py` without authentication | Apache-2.0 | Active | Library and CLI only |
| docling-serve (1.43.0) | Conversion, async tasks | One shared API key | MIT | 43 releases in 2026 | Service or CLI worker |
| NeMo DataDesigner (`data-designer` 1.2.0) | SFT and synthetic data as a pipeline with validators, judges, preview and resume | Library | Apache-2.0 | Active | Candidate generator; against Ollama or vLLM unverified |

What the upstream UIs teach:

- **Hand-wired forms fall behind.** About 127 of MS-SWIFT's 335 argument names have a widget (a rough count). LlamaBoard sets
  about 81 of 256 fields; the rest goes through `more_params` or `extra_args` text boxes [P].
- **Schema-driven settings stay complete.** H2O LLM Studio describes every field with its possible values,
  tooltip, order, dependencies and visibility, and saves configurations as YAML [P].
- **Configurations as files.** MS-SWIFT takes a configuration file as first argument (`swift sft cfg.yaml`) and
  turns each key into an option. LlamaBoard previews the command and saves its arguments [P].
- **No memory estimate upstream.** MS-SWIFT's dry run only prints the command. HF Accelerate's
  `estimate-memory` has no LoRA mode [P].
- **Every UI runs unauthenticated subprocesses.** None separates the web application from the process that runs
  jobs [P]. Luntu does.

What is missing everywhere:

- routing per file type;
- provenance and consent per file;
- deduplication across a whole project;
- an authenticated job layer;
- a preflight estimate;
- a settings form generated from the pinned schemas.

These are Luntu's own work. Everything else is reused.

## 5. Safe access to the other containers

| Option | How | Security | Fit |
| --- | --- | --- | --- |
| Socket in Luntu | Luntu calls the Docker API itself | Access to the socket equals root on the host; a read-only mount does not make the API read-only [P]. Any web flaw becomes host root | Rejected |
| Socket proxy | Tecnativa or linuxserver proxy between Luntu and Docker | Filters by API section and method only, not by mounts, privileges or image [P] | Rejected |
| Body-aware proxy | sockguard, wollomatic: allowlists for bind mounts, privileges, devices | Young projects; image allowlists are still on sockguard's roadmap [P, A] | Not yet |
| Authorization plugin | OPA's `docker-authz` with a policy on mounts and images | Strong, but fails open without a policy, needs TLS client certificates and a daemon change on every host [P] | Too heavy for loaf |
| Rootless Docker, userns-remap | Run the daemon or containers in a user namespace | Hardening only; no guarantee against kernel escalation, and the GPU setup is unverified [P, A] | Optional extra |
| **Runner with typed jobs** | A small loaf service holds the socket. Luntu sends typed requests over an internal network with a key. The runner builds every container from a fixed template | The socket stays out of the web application. The runner parses JSON, not documents. Its templates fix image, mounts, user, network and limits | **Chosen** |
| Long-running worker services | docling-serve and similar services on internal networks with narrow HTTP APIs | No socket needed, but services hold memory and the GPU, and code that loads plugins stays reachable | For docling-serve only, if conversion volume needs a warm service |

Two forms of the runner were possible:

- **As a Compose service.** This is the pattern of the terminal provisioner, the one component that already holds
  the socket [L]. It starts and stops with `loaf run research`, travels in the image archive, and runs on WSL2
  without systemd. **Chosen** (decision 3; [contract §8.2](#82-services)).
- **As a host process.** A systemd unit that `loaf integration` prints. It could take loaf's deployment lock, but it
  needs a service manager, and WSL2 hosts may run without systemd.

Both have the same power over Docker, so the difference is operational.

The rules for the runner:

- Luntu has no socket, no route out, read-only raw data and its own volume.
- The runner is reachable only from Luntu's internal network and takes only a bearer key.
- Job types come from a fixed list: convert, clean, generate, train, evaluate, measure and index. Each has a
  versioned JSON schema. M0 accepts `pt`, `sft` and `download` ([contract §8.5](#85-luntu-to-runner)).
- Each type has a template. The image is pinned by digest and started with `--pull never`. The user is non-root.
  The flags are `--read-only`, `--cap-drop ALL`, `no-new-privileges`, a bounded `/tmp`, CPU, memory and process
  limits, and `--network none`. Only generation and measurement jobs that need Ollama join `research-llm`.
- Mounts come only from fixed sources: the project's raw folders (read-only), the research models (read-only), the
  job's input files (read-only), and the job's own output folder.
- Never: the socket, `--privileged`, the host network, devices other than the leased GPU, or `docker exec` into
  running containers.
- Paths are resolved to their real location and refused when they leave their root. EXP-1 refuses checkpoint paths this way.
- Arguments are passed as an argument vector, never through a shell. YAML is read with a safe loader.
- Releases are not runner jobs. They change the deployment, so they stay with the loaf administrator.

The implementation of these rules is in the [implementation contract](#implementation-contract-for-m0).

## 6. Functional design

The design below is the target. M0 implements the parts marked in [§8](#8-options-effort-and-phases) and the
[contract](#implementation-contract-for-m0); the rest is later phases.

### 6.1 Components

```mermaid
flowchart LR
  R["Researcher, reviewer, data owner"] -->|"loopback or SSH tunnel"| G["Luntu gate"]
  G -->|"signed account header"| L["Luntu: no socket, no route out"]
  L -->|"typed job and key, internal network"| J["Job runner with the Docker socket"]
  J -->|"fixed template"| C["Convert worker: Docling, LibreOffice, kicad-cli"]
  J --> D["Clean worker: Data-Juicer"]
  J --> S["GPU worker loaf/swift: swift infer, pt, sft"]
  J --> M["Measure worker"]
  M -->|"research-llm"| O["Ollama"]
  RAW[("Raw data folders, read-only")] --> C
  C --> RD[("research-datasets volume")]
  D --> RD
  RD --> S
  MR[("models-research, read-only")] --> S
  S --> TR[("models-training volume")]
  D -->|"chunks and embeddings"| PG[("pgvector")]
  W["Open WebUI"] -->|"external knowledge"| PG
  W --> O
  A["loaf administrator"] -->|"loaf research export"| O
```

Technology:

- **Luntu.** A Python web application (aiohttp, which the worker image already carries) with a JSON API, SQLite for the
  ledger and review states. Progress arrives by server-sent events, because the gate refuses WebSockets [L]. Frameworks
  that need WebSockets (Streamlit, NiceGUI, Gradio's WebSocket modes) are therefore out.
- **Frontend.** SvelteKit with the static adapter, built in a pinned Node image at image build time; the browser
  calls only Luntu's JSON API. The decision and its measurements are in [M0](#frontend-stack-measured-on-2026-12-18).
- **Runner.** Standard library or aiohttp. A few hundred lines, with its own tests modelled on the terminal provisioner's.
- **Images.**
  - `loaf/luntu`: the application and the runner (M0).
  - `loaf/convert`: Docling with its models, LibreOffice, `kicad-cli`, GHDL and gitleaks, CPU and CUDA variants (later phase).
  - `loaf/datajuicer`: Data-Juicer with every operator dependency installed ahead of time (later phase).
  - The existing `loaf/swift` image.

### 6.2 Workflow and lineage

```mermaid
flowchart TD
  I["Inventory: hash, type, size, markings"] --> RT["Routing plan: tool and destination per file, preview, overrides"]
  RT --> Q["Quarantine: the data owner decides"]
  RT --> CV["Convert"]
  CV --> CL["Clean: normalise, redact, flag markings, deduplicate, score"]
  CL --> SP["Split by document: train, validation, held-out"]
  SP --> PT["PT corpus"] --> TP["swift pt"]
  SP --> CH["Chunks"] --> GEN["Generate SFT examples with the teacher"] --> FI["Filter and verify"] --> RV["Expert review"] --> SFT["SFT dataset"] --> TS["swift sft"]
  CH --> KB["Knowledge index in pgvector"]
  TP -->|"needs G4"| TS
  TS --> EV["Evaluate: validation split during training, held-out split through Ollama"] --> REQ["Release request"] --> EX["loaf research export by the administrator"] --> GR["Access grant in Open WebUI"]
```

M0 covers the training and evaluation part of this chain (`swift pt`, `swift sft`, the validation split, the
checkpoints) and the release by the administrator's export. The conversion, cleaning, generation, review and release
request are later phases.

How the chain stays traceable:

- **Manifests.** Every arrow is a job, and every job writes a manifest. A manifest records:
  - the inputs and outputs with their SHA-256;
  - the recipe and its version, and the resolved arguments;
  - the image digests and tool versions;
  - the seed, the account, the times and the exit status.

  Together the manifests form the lineage from each chat model back to the files it learned from. This is what
  P2.1 asks for. M0 writes the manifest of each run (RUI-14).
- **Splits.** They are made by document, before chunking, and frozen by digest. Generated examples therefore never
  leak a held-out document into training.
- **One converted text, three uses.** The PT corpus, the SFT chunks and the knowledge index come from the same
  converted text. The default destination of each source type follows the partition of the evaluation
  ([knowledge §4](knowledge.md#4-which-part-of-the-knowledge-base-goes-where)), for example:
  - requirements go to the knowledge index and SFT;
  - code goes to PT and to the knowledge index for exact lookup.

  The researcher can override it per route.
- **Knowledge index.** Luntu writes chunks and embeddings into a pgvector table, one collection per access group.
  - The Open WebUI administrator connects the table as external knowledge and grants access per connection [L].
  - Open WebUI embeds the queries itself, so Luntu must use the same embedding model and query prefix.
  - This needs the pgvector service of G5.

### 6.3 Choosing the tool per file

Luntu detects each file's type in three ways:

- from its first bytes, for example `%PDF`, the ZIP signature with `[Content_Types].xml`, or the OLE2 signature;
- from its extension;
- from markers in its folder, such as `.git`, `.kicad_pro` or `*.vhd` files beside a project file.

It then shows a plan before converting:

- the files and pages per route;
- samples of each route;
- the estimated CPU and GPU time.

The researcher can override routes by pattern, and the overrides are saved in the project's recipe.

| Source | Detection | Route and tool | Output |
| --- | --- | --- | --- |
| PDF with text | `%PDF` and a text layer | Docling, layout and tables, no OCR | Markdown and Docling JSON |
| Scanned PDF, images | No text layer, or an image type | Docling with OCR; a GPU is advisable | Markdown |
| DOCX, XLSX, PPTX | OOXML signature | Docling's own readers | Markdown, tables |
| DOC, XLS, PPT, RTF | OLE2 or RTF signature | LibreOffice in the worker converts to OOXML, then Docling | Markdown |
| ODT, ODS, ODP | ODF signature | Docling with its OpenDocument extra | Markdown |
| HTML, Markdown, AsciiDoc, LaTeX, CSV, EPUB, e-mail | Extension and content | Docling | Markdown |
| Visio | `.vsdx`, `.vsd` | LibreOffice Draw to PDF, then Docling; otherwise metadata only | Text of the shapes, or an inventory entry |
| ReqIF, tool exports, generic XML | Extension and root element | A small parser of the project: one record per requirement, with ID, text, attributes and links | JSONL for the index and SFT |
| Source code | Extension, shebang | Kept as text with a path header. Secrets scan with gitleaks; licence headers recorded | Text |
| VHDL, Verilog, SystemVerilog, constraints | `.vhd`, `.vhdl`, `.v`, `.sv`, `.xdc`, `.sdc`, `.tcl` | As code. GHDL checks the VHDL syntax | Text, check result |
| Git repository | `.git` | The baseline commit is taken; gitleaks also scans the history | Text per file |
| KiCad project | `.kicad_pro`, `.kicad_sch`, `.kicad_pcb` | `kicad-cli`: netlist, bill of materials, ERC and DRC reports, schematic as PDF for Docling | Text records |
| Altium, Eagle, OrCAD and other binary EDA formats | Extension, signature | Quarantine until the team exports PDF, netlist and bill of materials | Inventory entry |
| Gerber, drill, STEP, 3D models | Extension | Skipped; metadata only | Inventory entry |
| Archives | ZIP, 7z, tar | Unpacked inside the worker with limits on depth, count and size | Their members |
| Encrypted, unknown or binary | Signature | Quarantine or skip | Inventory entry |
| Files with classification or export-control markings | Text patterns after conversion | Quarantine; the data owner decides | Inventory entry |

### 6.4 Generating SFT data

| Engine | Strengths | Limits | Use |
| --- | --- | --- | --- |
| Ollama over `research-llm` | Already running. Structured output with a JSON schema [P]. Takes GGUF teachers | One parallel request by default, and loaf sets no other value [L]. Competes with chat for the GPU | Small runs, previews, GGUF-only teachers |
| MS-SWIFT `swift infer --infer_backend vllm` in a throw-away worker | Batch from a JSONL file to a JSONL file, without network [L]. vLLM's prefix caching is on by default and structured output (xgrammar 0.2.8, llguidance) is in the image [L]. About 19 times Ollama's peak throughput in Red Hat's benchmark [P] | Needs a safetensors teacher in the research store and an exclusive GPU lease. vLLM takes the whole GPU unless `gpu_memory_utilization` is set [L] | **Default for bulk generation** |
| `vllm run-batch` | OpenAI batch format | Present in the image, flags unverified [L] | Alternative to `swift infer` |
| `swift sample` (`distill` mode) | Several samples per prompt; resumable [L] | Needs an OpenAI-compatible server (`sampler_engine=client`) | Rejection sampling, later |
| Data-Juicer `generate_qa_from_text_mapper` | One operator in the cleaning pipeline | Generic prompt; output fields `query` and `response` | Quick drafts |
| NeMo DataDesigner 1.2.0 | Validators, judges, preview, resume [P] | A new dependency; untested against Ollama or vLLM | Later, if Luntu's own templates fall short |

Generation works in four steps:

1. **Render requests.** Prompt templates for each task type ([knowledge §7.1](knowledge.md#71-what-sft-should-teach))
   turn each chunk into requests.
2. **Run the teacher.** The requests become a JSONL file for the teacher job.
3. **Filter.** Each answer must cite its source chunk, a judge prompt scores it, and generated VHDL must pass GHDL
   in a container without network.
4. **Review.** The filtered examples go to the review queue.

Each example records the teacher, the template version and the source chunk. A teacher of 7–14B parameters in AWQ
fits a 16 GB card with room for the KV cache [E].

### 6.5 Settings: defaults first, everything reachable

| Tier | Who | What it shows |
| --- | --- | --- |
| Recipe | Every researcher | Objective, data and base model. Everything else comes from the recipe's validated defaults (P2.3) |
| Advanced | Every researcher | The full form generated from the pinned schemas, grouped and searchable (in M0: Advanced drawer). Values that differ from the recipe are highlighted. A run that uses a field the recipe has not qualified is marked "unqualified", and its release request says so |
| Raw | Accounts with the expert role | The exact configuration the runner passes, such as the YAML for `swift sft`. It is checked against the same schema and can be exported, so a run can be repeated outside Luntu |

**Schema sources.**

| Tool | Schema | Fields |
| --- | --- | --- |
| MS-SWIFT | Argument dataclasses with typed defaults, choices and `Args:` docstrings | 336 for `pt` and `sft`, 484 for RLHF, 156 for `infer`, 130 for `export`, 123 for `sample` [L] |
| Docling | Pydantic `model_json_schema()` | 41 top-level fields for PDF, 24 nested definitions [L] |
| Data-Juicer | Operator constructors and docstrings | Not checked [A] |

The overlay is versioned with each upstream pin. Per field it sets the tier, group, order, bounds, help text,
dependencies (for example LoRA fields only for `tuner_type lora`) and whether a recipe has qualified it. An upgrade
regenerates the schema and shows which fields were added, removed or changed.

**Always refused or set by the runner.**

| Tool | Fields |
| --- | --- |
| MS-SWIFT | `external_plugins`, `custom_register_path` and `trust_remote_plugins`, which import Python files [L]. Output and logging folders. Hub and reporting options that reach outside (`push_to_hub`, `hub_token`, `report_to` other than none) [A]. DeepSpeed configurations other than the bundled ones |
| Docling | `enable_remote_services`, `allow_external_plugins` and `artifacts_path` [L] |
| Data-Juicer | Operators that download or call external services, unless they point at the internal teacher |
| Every tool | Any path outside the job's mounts |

**Preflight before a job starts.**

- Token and sample counts with the base model's tokenizer.
- The length distribution against `max_length`, with the number of rows that truncation `delete` would drop.
- Memory from a formula, replaced by measured values after the first runs.
- GPU hours from the measured throughput, and the disk space needed.
- Known errors, such as packing without flash-attn or QLoRA without bitsandbytes.

The S3.8 check shows why the preflight matters: MS-SWIFT's UI defaults drop over-long rows without a message.

### 6.6 GPU and CPU sharing

The 16 GB card serves chat and research.

**What the GPU holds.**

- Ollama keeps up to three models resident for 5 minutes after their last use [P].
- vLLM takes the whole card unless `gpu_memory_utilization` is set [L].

**The runner's lease.**

- **One job at a time.** The runner gives each assigned GPU to one job only.
- **Admission.** It checks free memory with a throw-away probe and asks Ollama which models are resident. A job
  that does not fit waits.
- **Windows (later phase).** The loaf administrator can define windows, for example nights, in which the runner may ask
  Ollama to unload idle models (`keep_alive: 0`). It never does this silently (P2.1). M0 never unloads chat models.
- **Teacher and training jobs** set an explicit memory limit and run only when the card is free.
- **Optional Ollama settings.** `OLLAMA_KEEP_ALIVE` and `OLLAMA_MAX_LOADED_MODELS` would shrink chat's resident
  share. They would be new settings (OLL).

**CPU jobs.** Conversion and cleaning get CPU and memory limits from the settings, so chat stays responsive.
Docling takes 3.1 s per page on a CPU with OCR and tables [P]. 90,000 pages are therefore about 78 CPU hours,
spread over the cores the limit allows.

### 6.7 Accounts, roles and release

**Gate.** Luntu's sign-in is loaf's gate (`docker/luntu/gate.py`) with the accounts of `[research.ui] accounts_file`,
using the scrypt and permission rules of RUI-3. The gate forwards every request with three signed headers
([contract §8.3](#83-gate-to-luntu)). Luntu refuses requests without a valid signature. This is loaf's own code, not upstream code.

**Roles.**

| Role | Can | Status |
| --- | --- | --- |
| Researcher | Run projects and jobs | M0 |
| Reviewer | Work the review queue only | Later phase |
| Data owner | Decide on quarantined files | Later phase |
| Expert | Use the raw configuration | Later phase |

The loaf administrator creates accounts with `loaf research ui-account`. M0 has the researcher role only, and each
account sees only its own projects, datasets and runs (RUI-8).

**Ownership.** Every project, dataset and run has an owner and is private by default. Sharing with groups waits for P0.4.

**Release.**

1. The researcher opens the Release stage and copies the export command that Luntu shows for the chosen run's newest checkpoint.
2. The loaf administrator runs `loaf research export` and `loaf research measure`.
3. The Open WebUI administrator grants access (WUI-3, REL-1).

A release request filed in Luntu, with the measurement and a report, is a later phase (LUN-12). Submitter and approver
are different people (P2.4). An approver role in Luntu that triggers the export itself would move a deployment change
into Luntu: the export stops and restarts chat serving (SYS-4, I12). It is not planned.

### 6.8 Storage and transfer

The storage volumes, their mounts and their archive types are in the [contract, §8.2](#82-services).

### 6.9 Monitoring and the role of OpenLIT

**Luntu.** Luntu's ledger shows for each job:

- its state, times and exit status;
- the training log and the loss chart from the logged metrics (M0: live view, see [user interface](#user-interface));
- GPU seconds and peak memory, sampled by the runner (later phase);
- tokens and samples.

Its reports follow P2.5 (later phase). They work while OpenLIT is down.

**OpenLIT.** OpenLIT stays as it is (INS-1). Job summaries without content could go through the telemetry collector,
which needs a decision ([§10](#10-decisions-for-the-author), item 7).

## 7. Threat model

| Threat | Path | Control | Remaining risk |
| --- | --- | --- | --- |
| A document exploits a parser (PDF, Office through LibreOffice, image libraries, ZIP bombs) | Convert worker | No network, read-only root, non-root user, no capabilities, CPU, memory, process and time limits. Inputs read-only; output only into the job folder. Limits on unpacking | A kernel or container escape. Keep the host patched; gVisor for convert workers is an option [A] |
| Prompt injection in source documents poisons generated examples | Generator | Prompts treat source text as data. Filters, citation checks and review samples. Every example traces back to its chunk | Cannot be excluded. Review and held-out evaluation catch the effect |
| Secrets or personal data get memorised | Corpus | gitleaks and redaction before the corpus. Train only on data that every user of the model may read ([knowledge §11.1](knowledge.md#111-need-to-know-memorisation-and-classification)) | Redaction misses; sampling checks |
| A crafted job runs code (`external_plugins`, paths, YAML tags) | Runner | Typed requests. The runner checks the schema and denylist again. Argument vector without a shell; safe YAML loader; fixed images and mounts | Flaws in the runner's validation; tests as for the terminal provisioner |
| Path traversal and symbolic links | Projects, archives | Real paths are resolved inside allowlisted roots; links that leave are refused; archives are extracted safely | Low |
| Luntu is compromised, for example through script code in a document preview | Web application | No socket, no route out, read-only raw data. Content security policy; untrusted text is escaped (P2.5). The runner checks every request again | Access to all projects in Luntu's volume |
| The runner is compromised | Socket | Equals root on the host [P]. The runner is small, parses only JSON and is reachable only from Luntu's network | As for the terminal provisioner |
| Data leaves the host | Online mode | Luntu and its workers have no route out. Downloads run in their own worker with a route out, only for the download, and pin the resolved commit (RUI-5) | Downloads are not checked as `loaf download` is |
| One researcher reads another's project | Luntu | Owner checks in Luntu and in the runner; folders per project; group ACLs only after P0.4 | Until P0.4: private projects only |
| Chat models are changed through Ollama's API | `research-llm` | Only fixed-code measurement jobs join it | Trusted operators keep that power through the API (I6) |
| Research starves chat | GPU and CPU | Lease, limits, admission by free memory | Chat slows down while a training job runs |
| A package or model is fetched at run time | Data-Juicer's lazy installer, model hubs | All dependencies are installed in the image and models are staged and pinned. Workers have no network, so a fetch fails closed | Upgrades need re-qualification |
| A research model runs its own code | Custom modelling files | Models only from the pinned research store (MOD-3); teachers are reviewed before pinning | As for every research model |

## 8. Options, effort and phases

| Option | What | Build effort | For | Against |
| --- | --- | --- | --- | --- |
| A. Pilot by hand | The pilot from the [to-do](pilot.md), with training by hand | None; 30–45 engineer-days per project | No new code | Manual work repeats for each project; no ledger; researchers need a UI that runs commands. Not chosen |
| B. Thin launcher (P2.3) | Fixed recipes for conversion, cleaning, generation and training in a small form; review in files | 45–70 person-days [E] | Stays within P2.3; small | No routing preview, no review queue, few settings. Not chosen |
| C. Luntu in phases | As in [§6](#6-functional-design) | 132–204 person-days [E] | The whole goal | Ongoing maintenance |
| D. Adopt a platform | See [§4](#4-prior-art) | — | — | None covers the chain. AGPL or archived; no shared sign-in; would replace MS-SWIFT. Not chosen |

The author integrated Luntu on 2026-12-18, starting with M0; the later phases of option C follow as the author decides.
Phases of option C [E]. Each one ends with something usable:

| Phase | Content | Person-days | Gate | Status |
| --- | --- | --- | --- | --- |
| L0 Decide | Decisions of [§10](#10-decisions-for-the-author); requirement changes approved; shipped defaults fixed | 2–4 | Approved LUN requirements | Requirement changes approved and applied; shipped defaults open |
| L1 Base | Runner (typed jobs, templates, queue, cancellation, limits, ledger). Luntu's skeleton (projects, jobs, progress). The gate passes the account on. Settings, images, `loaf status` and `loaf docker` integration | 25–35 | A conversion job started in Luntu runs without network and is listed with its manifest | M0 in implementation: runner, gate, skeleton and training jobs. Conversion jobs later |
| L2 Data studio | Inventory and routing with preview and overrides; quarantine. Converters: Docling, LibreOffice, `kicad-cli`, the code path, the requirement export. Data-Juicer recipes and own operators. Corpus with splits; knowledge index | 30–45 | Stage 1 of the to-do runs from Luntu on the pilot sample | Later |
| L3 SFT data | Task templates; teacher jobs with vLLM and Ollama; filters and judges; GHDL checks; review queue; frozen splits | 25–40 | Stage 3 data comes from Luntu; reviewers need no files or scripts | Later |
| L4 Training | Recipe launcher for `pt` and `sft`; generated forms; raw configuration; preflight; GPU lease; charts from the training logs | 25–40 | The CPT and SFT pilots start from Luntu; the MS-SWIFT UI becomes optional | Recipes, forms, raw YAML, lease and charts in M0; preflight later |
| L5 Release and reports | Measurement jobs, comparison reports, release requests, archive type, guides, browser and security tests | 25–40 | The P2 gate: an engineer without ML experience completes the workflow | Later |
| **Total** | | **132–204** | About 7–10 months for one developer, 4–6 months for two | |

Maintenance: 2–5 person-days per upstream upgrade cycle for schemas, overlays, recipes and images [E]. Docling had
43 releases in 2026 and MS-SWIFT 34, so pin and upgrade quarterly.

Break-even: Luntu cuts the engineering of stages 1–3 per project from about 20–30 engineer-days to about 6–11
[E]. That saves 14–19 engineer-days per project, so on engineer time alone it pays off after roughly 7–15
projects. The stronger reasons are qualitative:

- Engineers without ML experience can work alone (the P2 gate).
- Researchers do not need a UI that runs arbitrary commands.

## 9. Requirement changes

The changes that the evaluation proposed and M0 refined. The author approved them on 2026-12-18
([author decision 1](#author-decisions-of-2026-12-18)); the wording lives in `docs/specification/requirements.md`,
which owns it. The status column gives the state of that file on 2026-12-18. Items changed there are unchecked.

| Requirement | Change | Status |
| --- | --- | --- |
| §1 roles | Researchers work in Luntu, loaf's research web UI. MS-SWIFT stays in the package as a command-line tool | Applied 2026-12-18 |
| SYS-7 | Luntu drives pinned upstream tools only through their command lines and configuration files | Applied 2026-12-18 |
| §9 intro | MS-SWIFT trains and evaluates research models as a command-line tool; researchers start it from Luntu | Applied 2026-12-18 |
| RES-2 | MS-SWIFT owns training and checkpoint evaluation; Luntu launches its command line with generated configurations; loaf adds no training code; the CLI keeps `loaf research measure` | Applied 2026-12-18 |
| RES-3 | The runner gives each assigned GPU to one training job at a time and never unloads chat models. Admission by free memory and resident models is LUN-9 | Applied 2026-12-18 |
| §9.2 | Titled "Luntu". `[research.ui]` keeps its name (author decision 3) | Applied 2026-12-18 |
| RUI-2 | The gate passes the account name to Luntu in a header signed with a secret only the gate and Luntu hold | Applied 2026-12-18 |
| RUI-5 | No route out and no Docker socket. With `online = true`, a typed download job into `hub/` or `datasets/` (author decision 4). The default is `false` in the requirement; see I1 | Applied 2026-12-18 |
| RUI-6 | Only the measurement worker joins `research-llm` | Applied 2026-12-18 |
| RUI-7 | Applies to the workers Luntu starts; otherwise unchanged | Applied 2026-12-18 |
| RUI-8 | A Luntu account starts only typed jobs (train `pt`, train `sft`, and download while `online` is true); its projects, datasets and runs are private to it | Applied 2026-12-18 |
| RUI-9 | Lists every research model whose type MS-SWIFT's registry detects; an unreadable model is listed and blocks nothing | Applied 2026-12-18 |
| RUI-10 | The runner is the only research service with the Docker socket; typed jobs with a bearer key; fixed worker templates | Applied 2026-12-18 |
| RUI-11 | `[research.ui] gpus`; automatic process count, batch size and accumulation; retry after out-of-memory, at most three times | Applied 2026-12-18 |
| RUI-12 | At most five settings per step; a form generated from the pinned schemas and raw YAML; refused fields | Applied 2026-12-18 |
| RUI-13 | System theme by default, light and dark; the frontend uses only Luntu's JSON API | Applied 2026-12-18 |
| RUI-14 | A manifest for every run | Applied 2026-12-18 |
| SRV-1, IMG-3, CFG-7, BAK-4, RST-5 | The new services `luntu` and `luntu-runner`, the image `loaf/luntu`, the runner key and the gate's signing secret, and Luntu's volumes and archive types. Wording only, with the implementation | Not yet in the specification; with the M0 implementation |
| RES-4 | bitsandbytes in the worker, only if QLoRA is wanted (G3) | Proposed for a later phase |
| EXP-7 | Also reads frozen Luntu evaluation sets (LUN-14 area) | Proposed for a later phase |
| REL-1 | The researcher files a release request in Luntu (LUN-12) | Proposed for a later phase |
| INS-1 | Only if job summaries go to OpenLIT (decision 7) | Open author decision ([§10](#10-decisions-for-the-author)) |
| SYS-5 and the shipped defaults | Settle the shipped values of the research keys against decision 4 (I1); settle SYS-5 against the chat tools that ship on (I2) | Open author decision ([§10](#10-decisions-for-the-author)) |

### Later-phase proposals LUN-1 to LUN-15

LUN-4, LUN-5 and LUN-7 are applied as RUI-10 and RUI-14 and are not repeated. LUN-8 is applied in part (RUI-12
without the recipe tier), and LUN-9 in part (RES-3 without admission). LUN-1 keeps its optional behaviour as RUI-1, and
the name is `[research.ui]` (decision 3). LUN-13 is applied in part: one typed download job is allowed when `online = true`
(decision 4). The other items are proposals for later phases, with their full wording:

- **LUN-1** Luntu is optional. `[research.ui] enabled = true|manual|false`; off, nothing of it is built or runs.
- **LUN-2** Luntu is reached only through its gate on loopback, with accounts from `loaf research ui-account` that
  carry roles. The gate passes the account in a signed header. Nobody registers themselves.
- **LUN-3** Luntu has no Docker socket and no route out. It reads the configured raw data folders read-only and
  writes only its own volumes.
- **LUN-6** Each file gets a route from its detected type:
  - Luntu shows the plan, with counts, samples and estimates, before conversion;
  - overrides are saved in the project's recipe;
  - unknown, encrypted or marked files go to quarantine.
- **LUN-8** Settings:
  - recipe defaults come first;
  - the advanced forms are generated from the pinned upstream schemas;
  - the raw configuration is shown and can be exported;
  - refused fields are never accepted.
- **LUN-9** The runner gives the GPU to one job at a time:
  - it admits a job only when free memory and Ollama's resident models leave room;
  - it never unloads chat models outside a window set by the loaf administrator.
- **LUN-10** SFT generation runs offline: MS-SWIFT batch inference with a teacher from the research store, or
  Ollama over `research-llm`. Every example records teacher, template version and source chunk.
- **LUN-11** Generated examples carry a state and a reviewer: generated, filtered, accepted, edited or rejected.
  Only accepted examples enter a dataset. Splits are made by document and frozen by digest.
- **LUN-12** Luntu files release requests. The loaf administrator exports and measures; the Open WebUI
  administrator grants access (REL-1).
- **LUN-13** Converter models, Data-Juicer resources and tool binaries are staged on the connected host and
  pinned. No worker installs or downloads anything at run time.
- **LUN-14** Projects, datasets and runs are private to their owner. Sharing waits until the group ACLs of P0.4
  pass their tests.
- **LUN-15** If G5 chooses pgvector: Luntu writes chunks and embeddings into one collection per access group. The
  Open WebUI administrator connects them as external knowledge and grants access.

## 10. Decisions for the author

Each item gives the current answer. Open items say what is still needed.

1. **Build Luntu?** **Decided 2026-12-18:** integrate Luntu into loaf, starting with M0 ([§8](#8-options-effort-and-phases)).
   Which later phases follow is open; it depends on how M0 performs on the author test.
2. **Standing decisions.** **Decided 2026-12-18:** the job layer and the change to RES-2 are approved, and SYS-7 is
   amended ([§9](#9-requirement-changes)). Open: the workbench beyond P2.3 for the later phases (L2 to L5).
3. **Runner form.** **Decided:** a Compose service like the terminal provisioner ([contract §8.2](#82-services)).
4. **Training at first.** **Decided 2026-12-18:** Luntu is the single training UI; the MS-SWIFT web UI is not part of loaf.
5. **Teacher engine.** Open (later phase L3). Recommendation: MS-SWIFT batch inference with a safetensors teacher in the
   research store and an exclusive GPU window, with Ollama for small runs. The alternative is Ollama only, with a new
   parallelism setting (G10).
6. **Knowledge publishing.** Open (later phase L2). Recommendation: Luntu indexes into pgvector and Open WebUI reads it as
   external knowledge, with G5. The alternative is researchers uploading files through Open WebUI.
7. **OpenLIT.** Open. Recommendation: keep INS-1 and show job metrics only in Luntu, which is the current design.
8. **Shipped defaults.** Open. The author's decision 4 makes `[research.ui] online` default to `false`; the shipped
   configuration sets it to `true` and enables the research keys (I1). SYS-5 vs. the shipped chat tools (I2) is open too.
9. **Licences.** Open (later phase). KiCad (GPL-3.0) and GHDL (GPL-2.0) binaries in a loaf image need their source offers in
   the licence guide. AGPL tools stay excluded unless decided otherwise.
10. **Roles.** Open (later phase). Reviewer, data owner and expert as Luntu roles; release approval by someone other
    than the submitter. M0 has the researcher role only.

## 11. Sources

Read on 2026-12-17. Local checks used the pinned images and the repository at ef2c231 with the working tree.

Loaf:

- [Requirements](../../specification/requirements.md), [research to-do](todo.md),
  [research proposal](platform.md), [development record](../../records/development.md) (decision 6, 2026-12-10),
  [dependencies D22–D24](../../issues/dependencies.md)
- [gate.py](../../../python-package/src/loaf/data/docker/luntu/gate.py),
  [training.py](../../../python-package/src/loaf/training.py),
  [terminal provisioner](../../../python-package/src/loaf/data/docker/terminal-server/provisioner.py),
  [compose.yml](../../../python-package/src/loaf/data/compose.yml), [config.ini](../../../config/config.ini)
- MS-SWIFT 4.6.2 in `loaf/swift`: `swift/arguments/base_args/base_args.py:90-130` (plugins),
  `swift/ui/llm_train/llm_train.py:253` (train stage), `swift/ui/llm_train/dataset.py:69` (`max_length`),
  `swift/pipelines/infer/infer.py`, `swift/arguments/sampling_args.py`
- vLLM 0.34.0 in `loaf/swift:rx-cuda`: `vllm/config/cache.py` (memory and prefix caching), the sleep routes, `run_batch.py`
- Open WebUI 0.13.4 in `loaf/open-webui`: `routers/knowledge.py:731-997` and `retrieval/external.py` (external
  knowledge connections)

Prior art:

- MS-SWIFT [v4.6.2 UI source](https://raw.githubusercontent.com/modelscope/ms-swift/v4.6.2/swift/ui/app.py),
  [PR #4687](https://github.com/modelscope/ms-swift/pull/4687), [#5739](https://github.com/modelscope/ms-swift/pull/5739),
  [#10559](https://github.com/modelscope/ms-swift/pull/10559), [releases](https://github.com/modelscope/ms-swift/releases)
- LLaMA-Factory [runner.py](https://raw.githubusercontent.com/hiyouga/LLaMA-Factory/main/src/llamafactory/webui/runner.py),
  [interface.py](https://raw.githubusercontent.com/hiyouga/LLaMA-Factory/main/src/llamafactory/webui/interface.py)
- [Transformer Lab](https://github.com/transformerlab/transformerlab-app) (archived 2026-12-13)
- [H2O LLM Studio configuration classes](https://raw.githubusercontent.com/h2oai/h2o-llmstudio/main/llm_studio/python_configs/base.py)
- [Unsloth README](https://raw.githubusercontent.com/unslothai/unsloth/main/README.md),
  [Unsloth Data Recipes](https://unsloth.ai/docs/new/studio/data-recipe)
- [Kiln licence](https://raw.githubusercontent.com/Kiln-AI/Kiln/main/LICENSE.txt),
  [Easy Dataset](https://raw.githubusercontent.com/ConardLi/easy-dataset/main/README.md),
  [AutoTrain Advanced](https://raw.githubusercontent.com/huggingface/autotrain-advanced/main/README.md),
  [Axolotl](https://raw.githubusercontent.com/axolotl-ai-cloud/axolotl/main/README.md),
  [data-designer](https://pypi.org/project/data-designer/)
- [Data-Juicer service.py](https://raw.githubusercontent.com/modelscope/data-juicer/main/service.py),
  [data-juicer-agents](https://github.com/datajuicer/data-juicer-agents)
- [docling-serve configuration](https://raw.githubusercontent.com/docling-project/docling-serve/main/docs/configuration.md),
  [docling-serve usage](https://github.com/docling-project/docling-serve/blob/main/docs/usage.md)
- [Accelerate memory estimator](https://huggingface.co/docs/accelerate/main/usage_guides/model_size_estimator),
  [Red Hat fine-tuning memory estimate](https://developers.redhat.com/articles/2026/03/04/estimate-gpu-memory-llm-fine-tuning-red-hat-ai)

Orchestration and engines:

- [OWASP Docker Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Docker_Security_Cheat_Sheet.html),
  [Docker engine security](https://docs.docker.com/engine/security/),
  [rootless mode](https://docs.docker.com/engine/security/rootless/),
  [authorization plugins](https://docs.docker.com/engine/extend/plugins_authorization/)
- [Tecnativa docker-socket-proxy](https://github.com/Tecnativa/docker-socket-proxy),
  [sockguard](https://github.com/CodesWhat/sockguard),
  [OPA docker-authz](https://github.com/open-policy-agent/opa-docker-authz),
  [GitLab Runner advanced configuration](https://docs.gitlab.com/runner/configuration/advanced-configuration/)
- [Ollama FAQ](https://docs.ollama.com/faq), [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)
- [vLLM sleep mode](https://docs.vllm.ai/en/latest/features/sleep_mode/),
  [vLLM structured outputs](https://docs.vllm.ai/en/stable/features/structured_outputs/),
  [vLLM GGUF](https://docs.vllm.ai/en/stable/features/quantization/gguf/)
- [Red Hat: Ollama vs. vLLM benchmarking](https://developers.redhat.com/articles/2025/08/08/ollama-vs-vllm-deep-dive-performance-benchmarking)
  (2025-08-08)
- [NVIDIA MPS](https://docs.nvidia.com/deploy/mps/index.html)

## M0 — first version

Scope of the first version that the author can evaluate. The author approved the requirement changes and the
decisions below on 2026-12-18; the specification carries them as [§9](#9-requirement-changes) shows.

### Scope

M0 covers the shortest path that produces a chat model, with no command execution for researchers:

| In M0 | Later phases ([§8](#8-options-effort-and-phases)) |
| --- | --- |
| Projects with a workflow view that detects each project's stage | Docling conversion, routing per file, quarantine |
| Datasets: upload or select MS-SWIFT JSONL, validation, preview, split | Data-Juicer cleaning, SFT generation, review queue |
| Training: `swift pt`, `swift sft` (LoRA, full), recipes with defaults; every MS-SWIFT argument one click away | RLHF, DPO and GRPO forms |
| Automatic batch size, gradient accumulation and process count for the assigned GPUs, with retry after out-of-memory | Memory preflight from measured profiles |
| Runs: queue, cancel, live log and loss chart, checkpoints, evaluation on the validation split (RUI-7) | Comparison reports, release requests |
| Models: research models and checkpoints; the exact `loaf research export` command to copy | Export and measurement started from Luntu |
| Accounts and sign-in through the gate | Roles (reviewer, data owner), pgvector knowledge |

### Architecture

```mermaid
flowchart LR
  R[Researcher] -->|loopback or SSH tunnel| G[research-ui-gate]
  G -->|signed account header| L["luntu: web app, no socket, no route out"]
  L -->|typed job and key, internal network| J["luntu-runner: holds the Docker socket"]
  J -->|fixed template, --network none| W["loaf/swift worker: swift pt / sft"]
  MR[("models-research, read-only")] --> W
  W --> TR[("training volume ui/")]
  L -->|read-only| TR
```

- **`luntu`**: the web application service. Image `loaf/luntu`: Python with aiohttp, about 100 MB, no CUDA, no
  MS-SWIFT. It keeps its ledger in SQLite on its own volume. Progress reaches the browser by server-sent events,
  because the gate refuses WebSockets.
- **`luntu-runner`** is a second service from the same image, built like the terminal provisioner. It is the only
  part that holds the Docker socket. It accepts only typed jobs from `luntu` with a bearer key, and starts
  `loaf/swift` workers with the flags `training.py` already uses (`--rm --pull never --read-only --cap-drop ALL`,
  `no-new-privileges`, non-root, `--network none`), plus CPU, memory and process limits and the assigned GPUs.
- **Settings schema.** At image build time, a step dumps the pinned MS-SWIFT `pt` and `sft` argument classes
  (336 fields each) into a JSON schema. The advanced form is generated from it. Fields that load code or reach
  outside are refused ([§6.5](#65-settings-defaults-first-everything-reachable)).
- **Automatic batch and parallelism.** Before a training job, the runner reads total and free memory of the assigned
  GPUs in a throw-away probe. It derives `NPROC_PER_NODE`, `per_device_train_batch_size` and
  `gradient_accumulation_steps` from model size, method, `max_length` and the recipe's global batch size. On
  out-of-memory it halves the per-device batch and doubles accumulation, at most three times. Each value is shown
  with its reason and can be overridden.
- **Checkpoints** stay below `ui/` of the training volume, where `loaf research export` and `loaf research list` read them.
- **Storage** follows the [contract, §8.2](#82-services).

### User interface

The look follows Open WebUI's layout without copying its code: a slim left sidebar, a quiet content area, cards
with few fields, and drawers for detail. Themes: System (default), Light and Dark, through CSS variables.

**Navigation.**

```text
┌────────────────┬───────────────────────────────────────────────────────────┐
│ + New project  │  Project "pcb-assistant"                                  │
│                │  Data ──●── Train ──○── Evaluate ──○── Release            │
│ PROJECTS       │                                                           │
│  pcb-assistant │  ┌ Train ───────────────────────────────────────────────┐ │
│  vhdl-helper   │  │ 1 Continued pre-training   done   loss 1.82         │ │
│                │  │ 2 Fine-tuning (SFT, LoRA)  running 41 %  ▁▂▃▅▆      │ │
│ WORKSPACE      │  │ + Add training step                                  │ │
│  Datasets      │  └──────────────────────────────────────────────────────┘ │
│  Models        │  Base model [Qwen3-4B ▾]  Dataset [pcb-qa v2 ▾]           │
│  Runs          │  Epochs [3]  Batch [auto: 4 × 8 on 1 GPU]                 │
│  Evaluation    │                               [Advanced ⚙]  [Start]       │
│                │                                                           │
│ ▣ GPU 0  71 %  │                                                           │
│ ☺ anna    ⚙    │                                                           │
└────────────────┴───────────────────────────────────────────────────────────┘
```

- **Projects** are the workflow, and the default view. The stepper shows a project's stage, detected from its
  artifacts: a dataset exists, a run finished, a checkpoint was evaluated, an export exists. Every research method
  fits the same four stages. Only Train repeats, as a chain of steps (continued pre-training, then SFT, later DPO), so
  the methods are steps inside Train, not top-level sections.
- **Workspace** lists the resources across projects: Datasets, Models (research models and checkpoints), Runs (every
  job with its log) and Evaluation (scores per checkpoint).
- **Advanced is one click away.** Each card shows at most five fields. "Advanced" opens a drawer with the full
  generated form, grouped and searchable, and a tab with the raw YAML that can be edited and exported.
- **Sidebar footer:** GPU state and queue, the account menu with theme and sign-out.
- **Desktop later:** the frontend is static files that call a JSON API. A desktop shell (Tauri, Electron) can load it unchanged.

### Frontend stack: measured on 2026-12-18

Measured on 2026-12-18 with a minimal SvelteKit 3 probe (Svelte 5.61, Vite 8.4, Tailwind 4.3, TypeScript 7.1,
static adapter), built in `node:24-slim`:

| | SvelteKit (static build) | Python, server-rendered (aiohttp, templates, small vanilla JS) |
| --- | --- | --- |
| Direct build dependencies | 9 npm packages | none beyond aiohttp, already in the stack |
| Packages in the lockfile | 71 | 0 |
| `node_modules` | 105 MB, build stage only | — |
| Build image | `node:24-slim`, 231 MB; loaf already pins a Node 24 image for MCPO | none |
| Shipped output | static files, 128 KB, 34 KB gzipped JS for a two-page probe; no Node at run time | templates and about 10–20 KB JS [E] |
| Supply chain | one more lockfile to pin, audit and stage; npm needs network only at build time on the connected host | unchanged |
| Upgrade churn | real: SvelteKit 3 had just dropped `svelte.config.js`, so the first probe build failed | low |
| Gain | reactive components for drawers, generated forms, live charts and the stepper; closest to Open WebUI's feel; typed API client; easiest path to a desktop app | simpler build and tests; generated forms and live updates need more hand-written JS; a richer UI later means a rewrite |

**Decision (2026-12-18):** SvelteKit with the static adapter ([author decision 2](#author-decisions-of-2026-12-18)).
The cost is limited to the build stage: one pinned lockfile and no Node at run time. The pinned versions are in
[D31](../../issues/dependencies.md#d31-luntu-frontend-build).

### Requirement changes

The requirement changes are in [§9](#9-requirement-changes), with their status. The research to-do's P2.3 note is in
[todo P2.3](todo.md#p23--research-recipe-catalog-and-no-code-usability).

### Verification

Open question 5 of the M0 proposal (a GPU run) is not answered by the decisions: no GPU is available on the development
host. M0 is tested on CPU with `loaf/swift` `cpu` and a tiny model; the automatic batch sizing is tested against
simulated GPU readings. The GPU run is the [author test](author-test.md#author-test-on-the-gpu-host).

## Author decisions of 2026-12-18

> Copied verbatim from the M0 proposal (its section 7). In item 1, "§5" is the proposal's requirement-change section, now [§9](#9-requirement-changes).


1. The requirement changes of §5 are approved and applied to the specification.
2. Frontend: SvelteKit with the static adapter.
3. Configuration: `[research.ui]` keeps its name.
4. Downloads (revised the same day): `loaf model` stays the pinned downloader for both stores. `[research.ui]
   online` stays as well (default `false`): when true, Luntu can start a typed download job. The runner then starts a
   disposable worker with a route out (network `research-online`) that fetches a Hugging Face model, safetensors
   only, or a dataset, pinned to the resolved commit, into `hub/` of the research model volume or `datasets/` of the
   training volume, with a manifest of repository, commit and file SHA-256s. Luntu itself never gets a route out
   (RUI-5).

## Implementation contract for M0

> Copied verbatim from the M0 proposal (its section 8). The sub-headings are numbered 8.1 to 8.6; the storage volumes and their rules are in 8.2.


The shared interfaces between the parts built in parallel. Paths are relative to `python-package/src/loaf/data/`.

### 8.1 Files and owners

| Part | Files |
| --- | --- |
| Backend and runner | `docker/luntu/luntu/` (Python package: `app.py`, `runner.py`, `autobatch.py`, `jobs.py`, `store.py`, `signing.py`), `docker/luntu/Dockerfile`, `docker/luntu/requirements.txt`, `docker/swift/schema.py` and its `COPY` line in `docker/swift/Dockerfile`; tests `tests/test_luntu_*.py` except the frontend ones |
| Frontend | `docker/luntu/web/` (SvelteKit project with `package-lock.json`; the static build lands in `web/build/`) |
| Integration | `compose.yml` and the `compose.research-*.yml` overlays, `docker/luntu/gate.py` (moved from `docker/swift/gate.py`), removal of `docker/swift/webui.py`, `config.py`, `config/config.ini`, `cli.py`, `training.py`, `publish.py`, `readiness.py`, `cleanup.py`, the packaging lists and the existing tests they touch |

### 8.2 Services

| Service | Image | User | Networks | Mounts | Secrets |
| --- | --- | --- | --- | --- | --- |
| `research-ui-gate` | `loaf/luntu` | as today | `research-ui`, `research-ui-backend` | none | accounts, signing key |
| `research-ui` (Luntu) | `loaf/luntu`, command `python3 -m luntu.app` | 1000 | `research-ui-backend` (alias `research-ui-backend`, port 7860), `luntu-runner` | `models-research` at `/models` ro; `models-training` subpath `ui` at `/runs` rw; volume `research-datasets` at `/datasets` rw; `sources_dir` at `/sources` ro; volume `luntu` at `/state` rw | signing key, runner key |
| `luntu-runner` | `loaf/luntu`, command `python3 -m luntu.runner` | root with no capabilities beyond what the socket needs, like the terminal provisioner | `luntu-runner` (internal), port 8090 | Docker socket; volume `luntu` at `/state` ro | runner key |

The runner learns everything it must pass to Docker from its environment: `LOAF_NAMESPACE`, the worker image
`loaf/swift:<namespace>`, the volume names of `models-research` and `models-training`, the volume name of `research-datasets`, the host path of
`sources_dir`, `LOAF_RESEARCH_UI_GPUS` (`all`, `none` or `0,1`), and whether the worker image is the `cpu`
variant.

The storage volumes, with what each holds and who uses it. Volume names carry the deployment prefix `loaf[-NAME]-`.

| Storage | Holds | Luntu | Workers | Archive type |
| --- | --- | --- | --- | --- |
| Host folder `[research.ui] sources_dir` (dataset sources, one subfolder each) | The owner's files in any structure and format: PDF, XLSX, DOCX, C, VHDL, JSONL … | `/sources`, read-only | The prepare worker (RUI-15), one subfolder, read-only. Training workers never mount it | None: it is the owner's data, backed up by the owner |
| Volume `models-research` (unchanged) | `NAME/` from `loaf model`; `hub/` from download jobs | `/models`, read-only | Training: read-only. Model download: `hub/` writable | `models-research` |
| Volume `research-datasets` (new) | Processed datasets, each a folder with its files and `dataset.json` (format, rows, SHA-256s, source, account): `samples/` (the settings layers' `research/datasets/`, copied in by loaf before each start), `accounts/ACCOUNT/ID/` (uploads, imports from `/data`, later conversions and generated SFT data), `hub/` (dataset downloads) | `/datasets`, read-write: it writes uploads and imports, and creates the output folder of each processing job | Training: only the job's dataset folders, read-only. Dataset download: its `hub/` folder writable | `research-datasets` (new, portable like `models-research`) |
| Volume `models-training` (narrowed) | Training outputs only: `ui/luntu/ACCOUNT/PROJECT/RUN/` (checkpoints, `train.log`, `manifest.json`) and the exports | `/runs` = `ui/`, read-write (it creates run folders) | Training: its run folder writable at `/out`; a checkpoint it continues from, read-only | `models-training` (no longer carries Luntu's state) |
| Volume `luntu` | Luntu's state: the SQLite ledger (projects, dataset and run records, review states), the schema cache, account preferences | `/state`, read-write | Never | `luntu` (new, belongs to its deployment) |

Rules:

- A training job reads datasets only from `research-datasets`. A source chosen in `/sources` is first imported (a folder of
  JSONL files, concatenated) or prepared (any other folder, by the `prepare` job of the `loaf/dataprep` image): Luntu
  writes it into `accounts/ACCOUNT/ID/` with its SHA-256, so every run trains on a frozen, recorded copy.
- The host copy folder of the settings layers' datasets and its `/datasets` bind mount go away: loaf copies those
  files into `samples/` of the volume before each start, read-only for accounts.
- Deleting a project never deletes datasets or runs that other projects use; datasets are owned by the account.
- Each store can be restored alone. Luntu marks a dataset, run or model whose files are missing as `missing` and
  never fails on it.
- Online dataset downloads go to `hub/` of `research-datasets`, no longer to `datasets/` of `models-training`.

### 8.3 Gate to Luntu

The gate forwards every request with three headers, and strips any of them that arrive from the browser:

- `X-Loaf-Account`: the account name.
- `X-Loaf-Account-Time`: Unix seconds.
- `X-Loaf-Account-Signature`: lowercase hex of HMAC-SHA256 over `"{account}\n{time}"` with the signing key
  (`/run/secrets/research-ui-signing`, 32 random bytes that loaf generates like the terminal key).

Luntu answers 401 when a header is missing, the signature is wrong or the time is more than 60 s off.

### 8.4 Luntu's JSON API (for the frontend)

All paths are below `/api/`. Responses are JSON. Errors are `{"error": "text"}` with a 4xx status.

| Method and path | Purpose |
| --- | --- |
| `GET me` | `{account}` |
| `GET projects`, `POST projects {name, description}` | List or create the account's projects |
| `GET projects/{id}` | Project with `stage` (`data`, `train`, `evaluate`, `release`), its datasets, runs in order, and `next` (a sentence that says what to do next) |
| `DELETE projects/{id}` | Only when it has no running job |
| `GET models` | Research models `[{name, path, model_type, size_bytes, readable, error}]` and checkpoints `[{path, run_id, step, train_loss, eval}]` |
| `GET datasets`, `POST datasets` (multipart: `name`, `project`, `file`) | List, or upload a JSONL file. The answer is the validation `{id, rows, format, errors[], sample[]}`. The datasets of `research-datasets` at `/datasets` and the JSONL files directly in `/sources` are listed; they are read-only and an import copies them |
| `GET datasets/{id}` | Metadata and the first 20 rows; for a prepared dataset also its `report` |
| `GET sources`, `POST sources/{name}/import`, `POST sources/{name}/prepare` | The subfolders of `/sources` `[{name, files, size, types, mode (import or prepare), truncated, prepared {run, status}}]`; import a folder of only JSONL files as one dataset; queue a `prepare` job (`{project?, name?}` answers `{id, dataset}`; follow `id` as a run of type `prepare`; 403 unless `prepare` is on). `GET settings` answers `{online, prepare, sources}` |
| `GET recipes` | `[{id, command, title, description, essentials[], defaults{}}]`: `sft-lora`, `sft-full`, `pt-lora`, `pt-full` |
| `GET schema/{command}` | `{swift_version, groups[{name, fields[{name, type, default, choices, help}]}], refused[]}` for `pt` and `sft` |
| `POST runs/plan {project, recipe, model, dataset, overrides{}}` | `{arguments{}, yaml, autobatch{nproc, per_device_batch, grad_accum, global_batch, reason, estimate_mib}, errors[]}` without starting anything |
| `POST runs` (same body) | Creates the run and queues it |
| `GET runs?project=`, `GET runs/{id}` | Runs with `status` (`queued`, `running`, `retrying`, `succeeded`, `failed`, `cancelled`), attempts, autobatch, checkpoints |
| `POST runs/{id}/cancel` | Cancel a queued or running run |
| `GET runs/{id}/events` | Server-sent events: `status`, `log` (lines), `metric` (`{step, epoch, loss, lr, eval{}}`) |
| `GET runs/{id}/export` | `{command}`: the `loaf research export` line for its newest checkpoint |
| `GET gpus` | `{mode: "gpu" or "cpu", gpus[{index, name, total_mib, free_mib}], running, queued}` |
| `GET settings` | `{online}`: whether downloads are possible |
| `POST downloads {kind: "model" or "dataset", repository, revision?}` | Only when online: queues a download job; 403 otherwise. The model then appears in `GET models` as `/models/hub/...`; the job is listed in `GET runs` with type `download` and streams events like a run |

### 8.5 Luntu to runner

HTTP on `http://luntu-runner:8090` with `Authorization: Bearer <runner key>`:

| Method and path | Purpose |
| --- | --- |
| `POST jobs {id, account, project, type, model, dataset, arguments{}, gpus}` | Validate and queue; 400 with reasons when refused. Type `download` with `{kind, repository, revision}` only when `LOAF_RESEARCH_UI_ONLINE=true` |
| `GET jobs/{id}` | Status, attempt, autobatch, exit code |
| `POST jobs/{id}/cancel` | Stop the worker |
| `GET gpus` | As in §8.4 |
| `GET schema/{command}` | The schema dumped from the worker image, kept in the runner's memory by image ID (the runner mounts `/state` read-only). Luntu, which owns `/state`, caches the answer there and serves it while the runner is unreachable |

The run folder is `ui/luntu/<account>/<project>/<run>/` of the training volume. Luntu creates it before it submits
the job. The worker writes only there: `train.log`, `manifest.json` and MS-SWIFT's checkpoints. The runner refuses any
folder that does not match this pattern. Uploaded datasets are `accounts/<account>/<id>/` of `research-datasets`, with the file and `dataset.json`.

### 8.6 Worker template

`loaf/swift:<namespace>`, `--pull never`, user 1000:1000, read-only root, `--cap-drop ALL`, `no-new-privileges`,
`--network none`, tmpfs `/tmp` 4 GB, shm 2 GB, memory, CPU and process limits, labels `loaf.research.worker=1` and
`loaf.luntu.job=<id>`. Mounts: `/models` ro, the run folder at `/out` rw, the job's dataset folders of `research-datasets` at `/datasets` ro,
and a checkpoint it continues from, ro. The training workers never mount `sources_dir`. Command: `swift pt|sft` with the generated configuration; arguments
go as an argument vector, never through a shell. The download worker is the only exception to `--network none`: it joins `research-online`, mounts only `hub/` of the research model volume or `hub/` of `research-datasets` rw, uses `HF_HUB_OFFLINE=0`, takes only `*.safetensors`, `*.json`, tokenizer and licence files (like `RESEARCH_FILES` in `models.py`) and writes a `loaf-download.json` manifest. `output_dir` is always `/out`, `model` must be `/models/NAME` or a downloaded snapshot below `/models/hub/`, and
`dataset` and `val_dataset` must lie below `/datasets`.
