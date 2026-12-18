# Evaluation: Luntu, one research UI for loaf's training workflows

Evaluation · 2026-12-17 · branch `llm-research` · for the author's decision; nothing implemented ·
[Knowledge-base training evaluation](llm-research-local.md) · [Knowledge-base training to-do](llm-research-todo.md) ·
[Requirements](../specification/requirements.md) · [Research to-do](../proposals/llm-research-todo.md)

The author proposes Luntu, the Loaf Unified Training UI. It is a web application for researchers that ties loaf's
training workflows together, from raw project data to a chat model that Open WebUI users can use. Luntu:

- picks the right converter for each kind of file;
- builds pre-training (PT) data with Docling and Data-Juicer;
- builds SFT data with Ollama or a better-suited engine;
- exposes as many settings as possible behind sensible defaults;
- reaches the other containers only through a safe path.

Each audience gets one application:

| Audience | Application |
| --- | --- |
| Users | Open WebUI |
| Administrators | OpenLIT |
| Researchers | Luntu |

This evaluation answers whether and how to build Luntu. It also checks the goal against loaf's existing
requirements, decisions and tools, and against the assumptions of the two earlier evaluations:

- Two research agents studied prior art and safe orchestration.
- Two experiment agents ran the conversion and generation toolchain in a separate namespace.
- An independent audit re-checked the earlier evaluations.

Evidence marks used below:

| Mark | Meaning |
| --- | --- |
| **[P]** | Paper, official documentation or source read |
| **[A]** | Abstract, search result or third-party claim only |
| **[L]** | Checked locally: in the pinned images `loaf/swift` (MS-SWIFT 4.6.2) and `loaf/open-webui` (Open WebUI 0.13.4 slim), or in this repository |
| **[X]** | Experiment on this evaluation's host (4 CPUs, 7 GB RAM, no GPU) in a separate `rx` namespace |
| **[E]** | Own estimate, to be measured |

## Contents

1. [Summary](#1-summary)
2. [The goal and the three applications](#2-the-goal-and-the-three-applications)
3. [Deep check of the baseline](#3-deep-check-of-the-baseline)
4. [Prior art](#4-prior-art)
5. [Safe access to the other containers](#5-safe-access-to-the-other-containers)
6. [Functional design](#6-functional-design)
7. [Threat model](#7-threat-model)
8. [Options, effort and phases](#8-options-effort-and-phases)
9. [Proposed requirement changes](#9-proposed-requirement-changes)
10. [Decisions for the author](#10-decisions-for-the-author)
11. [Sources](#11-sources)

## 1. Summary

**Verdict.** Luntu is feasible and fills a real gap. It is a larger and different product than loaf has been so
far, and it reverses three of the author's standing decisions. Build it only after those decisions have been taken
again on purpose, and build it in stages that each deliver something usable.

- **Nothing to adopt.** No maintained open-source project covers the whole chain offline with multi-user sign-in:
  convert, curate, generate, train, evaluate and export [P].
  - The nearest ones are Unsloth Studio, which is AGPL, and Transformer Lab, which was archived on 2026-12-13.
  - The building blocks exist and can be pinned: Docling, Data-Juicer, EvalScope, and MS-SWIFT's `pt`, `sft`,
    `infer`, `sample` and `export` commands.
  - Loaf's own `research export`, `measure` and `list` can be reused ([§4](#4-prior-art)).
- **What Luntu reverses.**
  - Decision 6 removed loaf's research controller and its job layer. The to-do strikes the job layer out with
    "needs a new design".
  - RES-2 says loaf adds no training commands, and SYS-7 allows only thin glue.
  - P2.3 says "do not build a general-purpose research workbench by default".

  Luntu is that new design and that workbench ([§3.2](#32-decisions-and-proposals-the-goal-touches)).
- **Safe access.** Luntu gets no Docker socket, no route out, and only read access to the raw data.
  - A small job runner owned by loaf holds the socket. It is built like the terminal provisioner, which already
    holds the socket today.
  - It accepts only typed job requests and starts throw-away workers from fixed templates.
  - Workers get no network, a read-only root filesystem and no capabilities: the same flags `training.py` uses
    today [L].
  - Releasing a model to chat stays a loaf administrator action through the CLI. Access grants stay with the Open
    WebUI administrator ([§5](#5-safe-access-to-the-other-containers), [§6.7](#67-accounts-roles-and-release)).
- **SFT engine.** For bulk generation, run the teacher model through MS-SWIFT's own batch inference
  (`swift infer --infer_backend vllm`).
  - It runs in a throw-away `loaf/swift` worker without network, on a safetensors teacher from the research store.
  - In Red Hat's benchmark, vLLM peaked at 793 tokens/s and Ollama at 41 [P]. Loaf configures no Ollama
    parallelism [L].
  - This adds no engine. vLLM already is MS-SWIFT's backend in the worker, and no chat server is added (NET-2,
    MOD-1).
  - Ollama over `research-llm` stays for small runs and GGUF-only teachers ([§6.4](#64-generating-sft-data)).
- **Settings.** Generate the advanced forms from the pinned upstream schemas. Show recipes with validated defaults
  first, and keep the raw configuration editable and exportable.
  - MS-SWIFT 4.6.2's `pt` and `sft` argument classes have 336 fields each [L]. Docling's PDF pipeline options have
    41 [L].
  - The upstream training UIs wire about a third of their fields by hand [P].
  - Fields that import code are refused: `external_plugins`, `custom_register_path`, `trust_remote_plugins`.
  - So are fields that reach outside: `push_to_hub`, and Docling's `enable_remote_services`
    ([§6.5](#65-settings-defaults-first-everything-reachable)).
- **OpenLIT is not an administration console.** It shows chat traces and nothing else (INS-1).
  Administration stays in the loaf CLI and the Open WebUI admin panel. Luntu keeps its own job ledger
  ([§6.9](#69-monitoring-and-the-role-of-openlit)).
- **Knowledge bases from the same text.** Open WebUI 0.13.4 can read an external pgvector table as a knowledge
  base, with access granted per connection [L]. Luntu can index the converted Markdown there. The same text also
  feeds PT and SFT ([§6.2](#62-workflow-and-lineage)).
- **Effort.**
  - The full Luntu takes about 130–205 person-days, plus 2–5 days per upstream upgrade cycle [E].
  - Recommended order:
    1. The data studio: inventory, routing, conversion, cleaning, SFT generation and expert review. Training
       stays in the MS-SWIFT web UI.
    2. The recipe launcher with the GPU lease.
    3. Release requests and reports ([§8](#8-options-effort-and-phases)).
- **Deep check.**
  - The shipped defaults switch the research UI on with `online = true`. That contradicts RUI-5, the configuration
    guide and SYS-5, and the documentation test fails on exactly this.
  - The audit found the earlier claim "the web UI cannot pre-train" wrong: the 4.6.2 UI has a `pt` train stage
    [L].
  - More in [§3.4](#34-assumptions-re-checked) and [§3.5](#35-inconsistencies-found-in-the-repository).

## 2. The goal and the three applications

| Role | Application | Today | With Luntu |
| --- | --- | --- | --- |
| Open WebUI user | Open WebUI | Chats with released chat models | Unchanged. Can also search the knowledge bases that Luntu indexes, where access is granted |
| Open WebUI administrator | Open WebUI admin panel | Accounts, groups, model access (WUI-3) | Also connects Luntu's knowledge collections and grants access to them |
| OpenLIT administrator | OpenLIT | Chat traces and dashboards (INS-1) | Unchanged |
| loaf administrator | `loaf` CLI | Deployment, models, exports, the accounts of every application | Also Luntu's accounts and roles, its raw data folders and GPU windows. Carries out releases |
| Researcher | Luntu | MS-SWIFT web UI, as a trusted operator who can run any command (RUI-8) | Projects and typed jobs, no command execution. The MS-SWIFT web UI stays for trusted operators as the expert mode |
| Reviewer (new) | Luntu | — | The review queue: accepts, edits or rejects generated examples |
| Data owner (new) | Luntu | — | The quarantine: decides on files with markings, personal data or third-party licences |

"OpenLIT for administrators" holds only for insight:

- OpenLIT cannot manage accounts, models, releases or jobs.
- Its own accounts see raw chat traces (INS-3).
- The actions Luntu needs belong to the loaf administrator and the Open WebUI administrator: creating accounts,
  setting data folders, releasing a model, granting access.
- One place to watch research jobs is Luntu's job ledger. Job summaries in OpenLIT would need a decision
  ([§6.9](#69-monitoring-and-the-role-of-openlit)).

## 3. Deep check of the baseline

### 3.1 Requirements against the goal

Every requirement group of the [specification](../specification/requirements.md), checked against Luntu.
"Amend" and "new" are proposals; [§9](#9-proposed-requirement-changes) words them.

| Requirements | Today | With Luntu | Proposal |
| --- | --- | --- | --- |
| §1 roles | Researchers operate the MS-SWIFT web UI | Researchers use Luntu. Reviewer and data owner are new roles | Amend |
| SYS-1, SYS-2 | Offline after preparation; nothing leaves the hosts | Docling's models, Data-Juicer's resources and the tool binaries must be staged on the connected host. Data-Juicer installs missing packages at run time [P], which must fail closed | Keep; new download parts |
| SYS-3, GEN-6, IMG-1 to IMG-3 | Pinned bases and packages | Three new images (converter, Data-Juicer, Luntu) and pinned converter models | Amend the IMG-3 list |
| SYS-4 | Every deployment change goes through the CLI | Jobs are not deployment changes; a release is | Keep: releases stay in the CLI |
| SYS-5, RES-1 | Optional services are off by default | Luntu is off by default | Keep. The shipped defaults break SYS-5 today ([§3.5](#35-inconsistencies-found-in-the-repository)) |
| SYS-6 | Least privilege | The runner holds the Docker socket, like the terminal provisioner | Keep. Document the runner as the second socket holder |
| SYS-7 | Thin glue, no reimplementation | Luntu is an application of its own. It drives upstream CLIs and configurations without forking them | Amend, or reject Luntu |
| GEN-2 | The launcher uses only the standard library | Luntu and the runner run in images, not in the launcher | Keep |
| GEN-5 | No upstream patches | None needed: Luntu writes configurations and calls CLIs | Keep |
| CFG-1 to CFG-7 | Settings layers; secrets list | A new `[research.luntu]` section, Luntu accounts and the runner key | Amend CFG-7 |
| LCH-1, LCH-6 | A lock across Compose transitions; local images only | The runner starts workers with `--pull never` and never runs Compose | Keep |
| SRV-1, SRV-4 | Profiles; every name starts with the namespace | Luntu, its gate and the runner join profile `research`. Workers are named `NAMESPACE-job-ID` | Amend SRV-1 |
| NET-1 to NET-5 | Only Open WebUI is published; internal networks | Luntu's gate listens on loopback; a new internal network connects Luntu and the runner; workers have no network. Open WebUI reaches a pgvector database if G5 chooses one, which is no model server (NET-2) | Amend for the new networks |
| OLL-1, OLL-2 | Context length and startup wait | GPU admission reads Ollama's resident models (`/api/ps`). Loaf sets no `OLLAMA_KEEP_ALIVE`, `OLLAMA_MAX_LOADED_MODELS` or `OLLAMA_NUM_PARALLEL` [L] | Optional new settings |
| WUI-3, WUI-6 | Model access control on; settings written at start | Knowledge connections and grants stay with the Open WebUI administrator. `VECTOR_DB` and `PGVECTOR_DB_URL` are environment-only and need a Compose change | Keep; G5 decides |
| MOD-1 to MOD-7 | Two stores, each with one format and engine | Teachers are research models (safetensors); embedding models are chat models (GGUF) | Keep. Promoting a CPT checkpoint into the research store is gap G4 |
| TRM, MCP-1, WEB-1 | Chat tools | Not used by Luntu | Keep |
| INS-1 to INS-4 | Chat traces only | Luntu's metrics stay in Luntu, or job summaries go to OpenLIT | Keep, or amend INS-1 ([decision 7](#10-decisions-for-the-author)) |
| RES-2 | MS-SWIFT owns training; loaf adds no training commands | Luntu launches `swift pt`, `sft`, `infer`, `sample` and `export` with generated configurations | Amend |
| RES-3 | Loaf does not divide the GPU | The runner leases the GPU to one job at a time and admits it only when chat leaves room | Amend |
| RES-4 | Worker variants | QLoRA needs bitsandbytes (G3). The converter and Data-Juicer images are separate | Amend if QLoRA is wanted |
| RUI-1 to RUI-9 | The MS-SWIFT web UI, its gate and accounts, offline | The gate pattern also serves Luntu and passes the account on. The MS-SWIFT UI becomes the expert mode; its own jobs bypass Luntu's lease and ledger (P2.2) | Keep; new LUN requirements |
| EXP-1 | Export takes checkpoints below `ui/` | Luntu writes its runs below `ui/luntu/`, so they stay exportable | Keep, or amend for a separate root |
| EXP-7, EXP-8 | Measurement through Ollama | Luntu asks the runner for the same measurement. Its evaluation files must lie in `config/research/datasets/`, which Luntu cannot write | Amend EXP-7 to also read frozen Luntu datasets |
| REL-1 to REL-3 | Measured and granted before users see it; chats never become datasets | Luntu files the release request with the measurement and report. The loaf administrator exports; the Open WebUI administrator grants access. Luntu never reads chats | Amend REL-1 to name the request; keep REL-3 |
| BAK-4, RST-5 | Archive types | Luntu's projects, corpora, datasets and ledger need a type. It is large and sensitive, so it stays out by default | Amend |
| PKG-4 | Licence guide | Docling (MIT), Data-Juicer (Apache-2.0), LibreOffice (MPL-2.0), KiCad (GPL-3.0), GHDL (GPL-2.0), gitleaks (MIT) | Amend the notice index |
| VER-1, VER-2 | Tests in their own namespaces; records | Browser tests for Luntu; the Playwright image exists | Keep |

### 3.2 Decisions and proposals the goal touches

| Decision or item | What it says | What Luntu does | Needed |
| --- | --- | --- | --- |
| Decision 6, 2026-12-10, recorded 2026-12-11 ([record](../records/development.md)) | Removed the research controller with its key, recipes and experiments. The job layer of [P2.1](../proposals/llm-research-todo.md#p21--jobs-and-offline-training) is struck out: "needs a new design" | Its runner is that new design: a queue, typed jobs, a key | Re-decide |
| MS-SWIFT owns research, 2026-12-12 (RES-2) | `loaf research train`, `evaluate` and `compare` were removed; training happens in the web UI | Launches training again, through MS-SWIFT's CLI | Re-decide |
| Ollama is the only chat engine, 2026-12-10 | vLLM chat serving, its routers and grants were removed | Runs vLLM only as MS-SWIFT batch inference in a throw-away worker; serves nothing | Consistent |
| Application-local accounts, 2026-12-10; [login service rejected](../proposals/rejected/login-service.md) | No central sign-in | Keeps its accounts in its gate, like the research UI | Consistent |
| [P0.3](../proposals/llm-research-todo.md#p03--prove-the-privacy-boundary) | Consent for learning; redaction before training export. Deny direct untrusted access to MS-SWIFT when the P2 execution boundary is added | The runner is that boundary; redaction is a pipeline stage | Implements |
| [P0.4](../proposals/llm-research-todo.md#p04--organizational-groups-and-resource-acls) | Group ACLs prepared; sharing stays disabled until qualified | Projects are private by default; sharing waits for P0.4 | Implements later |
| P2.1 | Persist submissions, arguments, versions, hardware, seeds, splits and hashes. Schedule the GPU; never evict serving silently | The job ledger and the GPU lease | Implements |
| [P2.2](../proposals/llm-research-todo.md#p22--research-execution-and-webui-isolation) | Treat the Gradio UI as code-capable. Ordinary researchers use recipes through a managed job API. Quotas also apply to work launched from the UI | Luntu is the managed path. The MS-SWIFT UI's own jobs cannot be limited without wrapping it | Implements; MS-SWIFT UI for trusted operators only |
| [P2.3](../proposals/llm-research-todo.md#p23--research-recipe-catalog-and-no-code-usability) | A small recipe catalog; a thin launcher only if needed; no general-purpose workbench by default; expose only qualified options | "As many settings as possible" goes beyond this. Tiers keep qualified recipes as the default and mark the rest as unqualified | Re-decide |
| [P2.4](../proposals/llm-research-todo.md#p24--candidate-workflow-and-release-gate) | Release gate. The researcher submits, an administrator approves; preferably different people | The release request | Implements |
| [P2.5](../proposals/llm-research-todo.md#p25--researcher-facing-comparison-and-experiment-reporting) | Owner-scoped comparison and reports that work without OpenLIT | Luntu's reports | Implements |
| [D23](../issues/dependencies.md#d23-ms-swift-web-ui) | The MS-SWIFT UI runs commands (GHSA-9g2v-fgfh-65rx); Gradio is pinned below 5.33 with advisories | Fewer people need that UI | Reduces exposure |

### 3.3 Existing tools

| Tool | Use in Luntu | Fit |
| --- | --- | --- |
| Ollama 0.40.18 | Embeddings for the knowledge index; generation for small runs; measurement | Good for small runs. Defaults: one parallel request, up to three resident models, kept 5 minutes after use; loaf changes none of them [P, L] |
| Open WebUI 0.13.4 slim | The users' application; knowledge search | Has external knowledge connections for pgvector, Qdrant, Milvus and OpenAI-compatible vector stores, with access per connection. Queries are embedded by Open WebUI itself. psycopg 3.3.4 and pgvector 0.4.2 are in the image [L] |
| OpenLIT | Chat insight | No job metrics, no administration |
| MS-SWIFT 4.6.2 CLI | `pt`, `sft`, `infer`, `sample`, `export`; a YAML or JSON configuration as first argument [P] | The engine for training and batch teacher inference |
| MS-SWIFT web UI | Expert mode | Has `pt` and `sft` train stages [L]; runs commands by design (D23) |
| `research-ui-gate` | Sign-in for Luntu | scrypt accounts, 12-hour cookie, four sign-ins at a time. Streams responses and refuses WebSockets [L]. It must learn to pass the account on |
| `training.py` worker flags | The runner's template | `--rm --pull never --network X --user U --read-only --cap-drop ALL --security-opt no-new-privileges:true --tmpfs /tmp` ([training.py:91](../../python-package/src/loaf/training.py)) [L] |
| `loaf research export`, `measure`, `list`, `keep` | Release and measurement | Export stops and restarts chat serving (I12), so it stays with the administrator |
| Terminal provisioner | Pattern for the runner | Loaf's own service (1,592 lines) that holds the Docker socket. It creates containers with a fixed host configuration for authenticated requests [L] |
| EvalScope in the worker | Checkpoint evaluation | Offline; BLEU, Rouge and accuracy (RUI-7) |
| Docling 2.159.1, docling-serve 1.43.0 | Converter | Options are pydantic models with a JSON schema [L]. docling-serve has an async API and an API key [P]. The CLI in a throw-away worker needs no service |
| Data-Juicer 1.6.4 | Cleaning, deduplication, LLM filters, QA generation | Needs its own image, because its pins conflict with `loaf/swift`. Installs packages at run time. Its `service.py` has no authentication [P] |
| `kicad-cli`, GHDL, gitleaks | Special routes | See [§3.4](#34-assumptions-re-checked) |
| Open Terminal, MCPO, SearXNG | — | Not used. Their networks stay closed to Luntu |

### 3.4 Assumptions re-checked

From the independent audit of the two earlier evaluations. The corrections are made in both documents:

| Assumption | Check | Result |
| --- | --- | --- |
| "The MS-SWIFT web UI cannot pre-train" ([evaluation §5.4](llm-research-local.md#54-in-ms-swift-462-and-loaf), G3) | Source of the 4.6.2 UI [L] | **Wrong.** The training tab has a Train Stage `pt` (`swift/ui/llm_train/llm_train.py:253`) and a chat-template switch. `loss_scale`, packing, streaming and the truncation strategy go into "Other params" |
| "Train with the web UI's defaults" (to-do S3.8) | UI defaults [L] | `max_length` is 1,024 and truncation is `delete`, so retrieval-style examples of about 2,500 tokens would be dropped silently. Luntu's preflight must count such rows ([§6.5](#65-settings-defaults-first-everything-reachable)) |
| "Run the teacher in Ollama with `OLLAMA_NUM_PARALLEL` 4–8" | `compose.yml`, CFG-2 [L] | Loaf has no such setting, and the teacher shares the chat GPU. New gap G10 |
| "Train and held-out splits are enough" | P2.4 | A validation split is needed for checkpoint evaluation; the held-out split is only for the final comparison |
| "Open WebUI's knowledge settings can be set in the admin panel" | Open WebUI source [L] | `VECTOR_DB`, `PGVECTOR_DB_URL` and `ENABLE_KB_EXEC` are environment-only. Loaf's Compose file fixes the environment |
| "Restricted tables through MCPO; groups through knowledge grants" | P0.3, P0.4, MCPO setup | MCPO tools are shared by every account. Group enforcement is unqualified until P0.4 |
| "Move datasets with `loaf export`" | BAK-4, `transfer.py` [L] | No archive type carries `data_dir` or replay slices |
| Requirement references in the gap table | Specification | "Only model server" is NET-2. G5 also touches NET-2, BAK-4/RST-5 and WUI-1; G7 touches RES-2; cloud GPUs touch SYS-2 |

From the research for this evaluation:

| Assumption | Check | Result |
| --- | --- | --- |
| A web application can start containers safely through a socket proxy | OWASP, Docker documentation, proxy projects [P] | Endpoint-level proxies such as Tecnativa's cannot restrict mounts, privileges or images. Body-aware proxies are young (sockguard: 21 stars). Docker's authorization plugins see the JSON body, but OPA's plugin fails open without a policy and needs TLS client certificates |
| Ollama is enough for SFT generation | Red Hat benchmark, A100 with an 8B model [P] | For tens of thousands of examples, no: 41 against 793 tokens/s at peak, P99 latency 673 against 80 ms |
| vLLM can use the GGUF chat models as teachers | vLLM documentation [P] | GGUF in vLLM is "highly experimental and under-optimized". Use a safetensors teacher (BF16, AWQ or FP8) from the research store, which MOD-3 already allows |
| The upstream UIs expose every setting | Field counts in MS-SWIFT 4.6.2 and LLaMA-Factory [P] | About a third. The rest goes through free-text fields (`more_params`, `extra_args`) |

From the experiments [X]:

<!-- EXP-RESULTS -->

### 3.5 Inconsistencies found in the repository

| # | Finding | Evidence | Proposed resolution |
| --- | --- | --- | --- |
| I1 | The shipped defaults switch on research training, the research UI and `online = true` | `config/config.ini:242`, `:248`, `:258` since ef2c231. The packaged defaults are a symlink to this file (`python-package/src/loaf/data/config/config.ini`). RUI-5 says "(default `false`)"; `docs/configuration.md:362-367` document `false`. `test_settings_table_lists_every_setting_with_its_shipped_value` fails three subtests, while the test record lists 51/51 | Restore `false` for the three keys, or change RUI-5 and the guide. Decide whether the checkout's working configuration should be the packaged default at all |
| I2 | SYS-5 says every optional service is off by default. The terminal server, MCPO, web search and both insight services ship with `enabled = true`, documented as such | `docs/configuration.md:336`, `:355`, `:358`, `:368`, `:370`; `git show 3ac0d05:config/config.ini` shows the terminal server on since the first commit | Reword SYS-5 ("off unless enabled; the shipped configuration enables …") or ship them off |
| I3 | Launcher logs were committed | `config/dist/logs/docker-rm.log` and `docker-rm.timings.json` in ef2c231; not ignored | Remove them and ignore `config/dist/logs/` |
| I4 | The `knowledge-adaptation` recipe is SFT + QLoRA, but the worker has no bitsandbytes [L] | [to-do P2.3](../proposals/llm-research-todo.md#p23--research-recipe-catalog-and-no-code-usability), [G3](llm-research-local.md#12-gaps-in-loaf-and-decisions-for-the-author) | Add bitsandbytes (G3), or make the recipe LoRA |
| I5 | RES-3 leaves GPU sharing to the operators; P2.1 asks for admission without silent eviction; nothing enforces it | Requirements, to-do | Luntu's lease ([§6.6](#66-gpu-and-cpu-sharing)) |
| I6 | Any container on `research-llm` can create, pull or delete chat models through Ollama's unauthenticated API | RUI-6, RUI-8, proposal U6 | Accepted for trusted operators. Luntu's workers join that network only for generation and measurement jobs that run fixed code |
| I7 | REL-1 is unchecked, and nothing records the administrator's approval | Requirements | Luntu's release request record |

## 4. Prior art

| Project (version, date) | Covers | Accounts | Licence | State | Fit for loaf |
| --- | --- | --- | --- | --- | --- |
| MS-SWIFT web UI (4.6.2, 2026-12-07) | Train (`pt`, `sft`), RLHF, GRPO, inference, export, evaluation, sampling. No conversion, curation or generation | None; warns about remote code execution | Apache-2.0 | 34 releases in 2026; `5.0.0.dev1` on PyPI | Already loaf's expert mode |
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
  jobs [P].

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
| **Runner with typed jobs** | A small loaf service holds the socket. Luntu sends typed requests over an internal network with a key. The runner builds every container from a fixed template | The socket stays out of the web application. The runner parses JSON, not documents. Its templates fix image, mounts, user, network and limits | **Recommended** |
| Long-running worker services | docling-serve and similar services on internal networks with narrow HTTP APIs | No socket needed, but services hold memory and the GPU, and code that loads plugins stays reachable | For docling-serve only if conversion volume needs a warm service |

Two forms of the runner are possible:

- **As a Compose service.** This is the pattern of the terminal provisioner, the one component that already holds
  the socket [L]. It starts and stops with `loaf run research`, travels in the image archive, and runs on WSL2
  without systemd.
- **As a host process.** This could be a systemd unit that `loaf integration` prints. It could take loaf's
  deployment lock, but it needs a service manager, and WSL2 hosts may run without systemd.

Both have the same power over Docker, so the difference is operational. **The Compose service is recommended.**

The rules for the runner:

- Luntu has no socket, no route out, read-only raw data and its own volume.
- The runner is reachable only from Luntu's internal network and takes only a bearer key.
- Job types come from a fixed list: convert, clean, generate, train, evaluate, measure and index. Each has a
  versioned JSON schema.
- Each type has a template. The image is pinned by digest and started with `--pull never`. The user is non-root.
  The flags are `--read-only`, `--cap-drop ALL`, `no-new-privileges`, a bounded `/tmp`, CPU, memory and process
  limits, and `--network none`. Only generation and measurement jobs that need Ollama join `research-llm`.
- Mounts come only from fixed sources:
  - the project's raw folders, read-only;
  - the research models, read-only;
  - the job's input files, read-only;
  - the job's own output folder.
- Never: the socket, `--privileged`, the host network, devices other than the leased GPU, or `docker exec` into
  running containers.
- Paths are resolved to their real location and refused when they leave their root. EXP-1 already refuses
  checkpoint paths this way.
- Arguments are passed as an argument vector, never through a shell. YAML is read with a safe loader.
- Releases are not runner jobs. They change the deployment, so they stay with the loaf administrator.

## 6. Functional design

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
  C --> RD[("research-data volume")]
  D --> RD
  RD --> S
  MR[("models-research, read-only")] --> S
  S --> TR[("models-training volume")]
  D -->|"chunks and embeddings"| PG[("pgvector")]
  W["Open WebUI"] -->|"external knowledge"| PG
  W --> O
  A["loaf administrator"] -->|"loaf research export"| O
```

Proposed technology [E]:

- **Luntu.** A Python web application (aiohttp, which the worker image already carries), server-rendered pages
  that update parts of the page, and SQLite for the ledger and review states.
  - Progress arrives by server-sent events or polling. The gate refuses WebSockets [L], which also rules out UI
    frameworks that need them (Streamlit, NiceGUI, Gradio's WebSocket modes).
  - No Node build chain needs to be staged offline.
- **Runner.** Standard library or aiohttp. A few hundred lines, with its own tests modelled on the terminal
  provisioner's.
- **Images.**
  - `loaf/luntu`: the application and the runner.
  - `loaf/convert`: Docling with its models, LibreOffice, `kicad-cli`, GHDL and gitleaks, CPU and CUDA variants.
  - `loaf/datajuicer`: Data-Juicer with every operator dependency installed ahead of time.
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

How the chain is kept traceable:

- **Manifests.** Every arrow is a job, and every job writes a manifest. A manifest records:
  - the inputs and outputs with their SHA-256;
  - the recipe and its version, and the resolved arguments;
  - the image digests and tool versions;
  - the seed, the account, the times and the exit status.

  Together the manifests form the lineage from each chat model back to the files it learned from. This is what
  P2.1 asks for.
- **Splits.** They are made by document, before chunking, and frozen by digest. Generated examples therefore never
  leak a held-out document into training.
- **One converted text, three uses.** The PT corpus, the SFT chunks and the knowledge index come from the same
  converted text. The default destination of each source type follows the partition of the earlier evaluation
  ([§4 there](llm-research-local.md#4-which-part-of-the-knowledge-base-goes-where)), for example:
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

Luntu's generator works in four steps:

1. **Render requests.** Prompt templates for each task type of the earlier evaluation
   ([§7.1 there](llm-research-local.md#71-what-sft-should-teach)) turn each chunk into requests.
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
| Advanced | Every researcher | Forms generated from the pinned schemas, grouped and ordered by a curated overlay. Values that differ from the recipe are highlighted. A run that uses a field the recipe has not qualified is marked "unqualified", and its release request says so |
| Raw | Accounts with the expert role | The exact configuration the runner will pass, such as the YAML for `swift sft job.yaml`. It is checked against the same schema and exportable with the command line, so a run can be repeated outside Luntu |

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
| MS-SWIFT | `external_plugins`, `custom_register_path` and `trust_remote_plugins`, which import Python files [L]. Output and logging folders. Hub and reporting options that reach outside (`push_to_hub`, `hub_token`, `report_to` other than TensorBoard) [A]. DeepSpeed configurations other than the bundled ones |
| Docling | `enable_remote_services`, `allow_external_plugins` and `artifacts_path` [L] |
| Data-Juicer | Operators that download or call external services, unless they point at the internal teacher |
| Every tool | Any path outside the job's mounts |

**Preflight before a job starts.**

- Token and sample counts with the base model's tokenizer.
- The length distribution against `max_length`, with the number of rows that truncation `delete` would drop.
- Memory from a formula, replaced by measured values after the first runs.
- GPU hours from the measured throughput, and the disk space needed.
- Known errors, such as packing without flash-attn or QLoRA without bitsandbytes.

The audit's S3.8 finding shows why the preflight matters: the UI defaults would have dropped most examples
without a message.

### 6.6 GPU and CPU sharing

The 16 GB card serves chat and research.

**What the GPU holds today.**

- Ollama keeps up to three models resident for 5 minutes after their last use [P].
- vLLM takes the whole card unless `gpu_memory_utilization` is set [L].
- MS-SWIFT UI jobs run outside every lease.

**The runner's lease.**

- **One job at a time.** The runner gives the GPU to one job only.
- **Admission.** It checks free memory with a throw-away probe and asks Ollama which models are resident. A job
  that does not fit waits.
- **Windows.** The loaf administrator can define windows, for example nights, in which the runner may ask Ollama
  to unload idle models (`keep_alive: 0`). It never does this silently (P2.1).
- **Teacher and training jobs** set an explicit memory limit and run only in a window or when the card is free.
- **Optional Ollama settings.** `OLLAMA_KEEP_ALIVE` and `OLLAMA_MAX_LOADED_MODELS` would shrink chat's resident
  share. They would be new settings (OLL).
- **The MS-SWIFT UI.** When Luntu launches training, set its `enabled` to `manual`, and document that its jobs
  need a window too.

**CPU jobs.** Conversion and cleaning get CPU and memory limits from the settings, so chat stays responsive.
Docling takes 3.1 s per page on a CPU with OCR and tables [P]. 90,000 pages are therefore about 78 CPU hours,
spread over the cores the limit allows.

### 6.7 Accounts, roles and release

**Gate.** A second instance of loaf's gate with its own accounts file (`[research.luntu] accounts_file`), using the
scrypt and permission rules of RUI-3. It adds two headers:

- `X-Loaf-Account`;
- an HMAC over the account, its roles and the time, with a key that only the gate and Luntu share.

Luntu refuses requests without a valid signature. This changes loaf's own code, not upstream code.

**Roles.**

| Role | Can |
| --- | --- |
| Researcher | Run projects and jobs |
| Reviewer | Work the review queue only |
| Data owner | Decide on quarantined files |
| Expert | Use the raw configuration |

The loaf administrator assigns roles with `loaf research ui-account`.

**Ownership.** Every project, dataset and run has an owner and is private by default. Sharing with groups waits
for P0.4.

**Release.**

1. The researcher files a release request with the checkpoint, its measurement, a report, and any unqualified
   settings marked.
2. The loaf administrator runs `loaf research export` and `loaf research measure`. Luntu shows the exact commands.
3. The Open WebUI administrator grants access (WUI-3, REL-1).

Submitter and approver are different people (P2.4). An approver role in Luntu that triggers the export itself
would move a deployment change into Luntu: the export stops and restarts chat serving (SYS-4, I12). It is not
recommended now.

### 6.8 Storage and transfer

| Data | Where | Archive |
| --- | --- | --- |
| Raw sources | Host folders that the loaf administrator lists in the settings, mounted read-only. Luntu cannot add folders | Not carried; moved by hand |
| Inventories, converted documents, corpora, generated and reviewed examples, ledger, reports | A new volume `research-data` | A new type `research-data`, out by default because it is large and sensitive |
| Training datasets | `datasets/` of the training volume, which the MS-SWIFT web UI also reads | `models-training` |
| Evaluation sets | Frozen datasets of `research-data`. `measure` reads only `config/research/datasets/` today (EXP-7) | Amend EXP-7 |
| Runs and checkpoints | `ui/luntu/RUN/` of the training volume, so `loaf research export` accepts them (EXP-1) | `models-training` |
| Knowledge index | pgvector volume (G5) | New type (BAK-4, RST-5) |

### 6.9 Monitoring and the role of OpenLIT

**Luntu.** Luntu's ledger shows for each job:

- its state, times and exit status;
- GPU seconds and peak memory, sampled by the runner;
- tokens and samples.

It draws MS-SWIFT's TensorBoard logs as charts, and its reports follow P2.5. They work while OpenLIT is down.

**OpenLIT.** OpenLIT stays as it is (INS-1). If administrators want research jobs there too, the runner could send
job summaries without content through the telemetry collector. P2.1 already suggests "emit summary OTLP", but
INS-1 says nothing else is collected. That is decision 7.

## 7. Threat model

| Threat | Path | Control | Remaining risk |
| --- | --- | --- | --- |
| A document exploits a parser (PDF, Office through LibreOffice, image libraries, ZIP bombs) | Convert worker | No network, read-only root, non-root user, no capabilities, CPU, memory, process and time limits. Inputs read-only; output only into the job folder. Limits on unpacking | A kernel or container escape. Keep the host patched; gVisor for convert workers is an option [A] |
| Prompt injection in source documents poisons generated examples | Generator | Prompts treat source text as data. Filters, citation checks and review samples. Every example traces back to its chunk | Cannot be excluded. Review and held-out evaluation catch the effect |
| Secrets or personal data get memorised | Corpus | gitleaks and redaction before the corpus. Train only on data that every user of the model may read ([§11.1 there](llm-research-local.md#111-need-to-know-memorisation-and-classification)) | Redaction misses; sampling checks |
| A crafted job runs code (`external_plugins`, paths, YAML tags) | Runner | Typed requests. The runner checks the schema and denylist again. Argument vector without a shell; safe YAML loader; fixed images and mounts | Flaws in the runner's validation; tests as for the terminal provisioner |
| Path traversal and symbolic links | Projects, archives | Real paths are resolved inside allowlisted roots; links that leave are refused; archives are extracted safely | Low |
| Luntu is compromised, for example through script code in a document preview | Web application | No socket, no route out, read-only raw data. Content security policy; untrusted text is escaped (P2.5). The runner checks every request again | Access to all projects in Luntu's volume |
| The runner is compromised | Socket | Equals root on the host [P]. The runner is small, parses only JSON and is reachable only from Luntu's network | As for the terminal provisioner |
| Data leaves the host | Online mode | Luntu and its workers never get a route out. Downloads happen only through `loaf download` on the connected host (SYS-1) | None beyond today |
| One researcher reads another's project | Luntu | Owner checks in Luntu and in the runner; folders per project; group ACLs only after P0.4 | Until P0.4: private projects only |
| Chat models are changed through Ollama's API | `research-llm` | Only fixed-code generation and measurement jobs join it | Trusted operators of the MS-SWIFT UI keep that power (RUI-8) |
| Research starves chat | GPU and CPU | Lease, windows, limits | Chat slows down during windows |
| A package or model is fetched at run time | Data-Juicer's lazy installer, model hubs | All dependencies are installed in the image and models are staged and pinned. Workers have no network, so a fetch fails closed | Upgrades need re-qualification |
| A research model runs its own code | Custom modelling files | Models only from the pinned research store (MOD-3); teachers are reviewed before pinning | As today |

## 8. Options, effort and phases

| Option | What | Build effort | For | Against |
| --- | --- | --- | --- | --- |
| A. As today | The pilot by hand from the [to-do](llm-research-todo.md); training in the MS-SWIFT web UI | None; 30–45 engineer-days per project | No new code | Manual work repeats for each project; no ledger; every researcher holds a UI that runs commands |
| B. Thin launcher (P2.3) | Fixed recipes for conversion, cleaning, generation and training in a small form; review in files | 45–70 person-days [E] | Stays within P2.3; small | No routing preview, no review queue, few settings |
| C. Luntu in phases | As in [§6](#6-functional-design) | 132–204 person-days [E] | The whole goal | Reverses decisions; ongoing maintenance |
| D. Adopt a platform | See [§4](#4-prior-art) | — | — | None covers the chain. AGPL or archived; no shared sign-in; would replace MS-SWIFT |

Phases of option C [E]. Each one ends with something usable:

| Phase | Content | Person-days | Gate |
| --- | --- | --- | --- |
| L0 Decide | Decisions of [§10](#10-decisions-for-the-author); requirement changes approved; shipped defaults fixed | 2–4 | Approved LUN requirements |
| L1 Base | Runner (typed jobs, templates, queue, cancellation, limits, ledger). Luntu's skeleton (projects, jobs, progress). The gate passes the account on. Settings, images, `loaf status` and `loaf docker` integration | 25–35 | A conversion job started in Luntu runs without network and is listed with its manifest |
| L2 Data studio | Inventory and routing with preview and overrides; quarantine. Converters: Docling, LibreOffice, `kicad-cli`, the code path, the requirement export. Data-Juicer recipes and own operators. Corpus with splits; knowledge index | 30–45 | Stage 1 of the to-do runs from Luntu on the pilot sample |
| L3 SFT data | Task templates; teacher jobs with vLLM and Ollama; filters and judges; GHDL checks; review queue; frozen splits | 25–40 | Stage 3 data comes from Luntu; reviewers need no files or scripts |
| L4 Training | Recipe launcher for `pt` and `sft`; generated forms; raw configuration; preflight; GPU lease and windows; charts from the training logs | 25–40 | The CPT and SFT pilots start from Luntu; the MS-SWIFT UI becomes optional |
| L5 Release and reports | Measurement jobs, comparison reports, release requests, archive type, guides, browser and security tests | 25–40 | The P2 gate: an engineer without ML experience completes the workflow |
| **Total** | | **132–204** | About 7–10 months for one developer, 4–6 months for two |

Maintenance: 2–5 person-days per upstream upgrade cycle for schemas, overlays, recipes and images [E]. Docling had
43 releases in 2026 and MS-SWIFT 34, so pin and upgrade quarterly.

Break-even: Luntu cuts the engineering of stages 1–3 per project from about 20–30 engineer-days to about 6–11
[E]. That saves 14–19 engineer-days per project, so on engineer time alone it pays off after roughly 7–15
projects. The stronger reasons are qualitative:

- Engineers without ML experience can work alone (the P2 gate).
- Researchers no longer need a UI that runs arbitrary commands.

## 9. Proposed requirement changes

These are proposals only; the specification changes only with the author's approval.

**Amend:**

- **§1 roles:** researchers work in Luntu. The MS-SWIFT web UI is for trusted operators. Reviewer and data owner
  are new roles.
- **SYS-7:** loaf may ship its own research application that drives pinned upstream tools through their CLIs and
  configurations, without forking or patching them.
- **RES-2:** MS-SWIFT owns training and checkpoint evaluation. Luntu launches MS-SWIFT's CLI with generated
  configurations; loaf adds no training code of its own.
- **RES-3:** the runner leases the GPU for Luntu's jobs, with admission and without silent eviction.
- **RES-4:** bitsandbytes, if QLoRA is wanted (G3).
- **SRV-1, IMG-3, CFG-7, BAK-4, RST-5:** the new services, images, secrets and archive type.
- **EXP-7:** also reads frozen Luntu evaluation sets.
- **REL-1:** the release request in Luntu.
- **INS-1:** only if job summaries go to OpenLIT.
- **SYS-5 and the shipped defaults:** as decided for I1 and I2.

**New, in a section "9.5 Luntu":**

- **LUN-1** Luntu is optional. `[research.luntu] enabled = true|manual|false` defaults to `false`; off, nothing
  of it is built or runs.
- **LUN-2** Luntu is reached only through its gate on loopback, with accounts from `loaf research ui-account` that
  carry roles. The gate passes the account in a signed header. Nobody registers themselves.
- **LUN-3** Luntu has no Docker socket and no route out. It reads the configured raw data folders read-only and
  writes only its own volume.
- **LUN-4** Every job is a typed request: recipe and version, inputs by digest, parameters. The runner checks it
  against the pinned schema and a denylist. It starts a throw-away worker from a pinned local image:
  - with the flags of `training.py` (`--rm --pull never --read-only --cap-drop ALL`, `no-new-privileges`,
    non-root);
  - with CPU, memory and process limits;
  - with `--network none`, unless the recipe needs `research-llm`.
- **LUN-5** A worker mounts only its inputs read-only, the research models read-only, and its output folder.
  Never the socket, other host paths or other projects.
- **LUN-6** Each file gets a route from its detected type:
  - Luntu shows the plan, with counts, samples and estimates, before conversion;
  - overrides are saved in the project's recipe;
  - unknown, encrypted or marked files go to quarantine.
- **LUN-7** Every artifact has a manifest: inputs and outputs with SHA-256, recipe and version, resolved
  arguments, image digests, tool versions, seed, account, times and exit status.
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

1. **Build Luntu?** Option C in phases, B or A ([§8](#8-options-effort-and-phases)).
   - Recommendation: C, starting with the data studio (L1–L3), if more than a handful of projects will go through
     the pipeline, or if engineers without ML experience must work alone.
   - Otherwise B.
2. **Re-decide the standing decisions.** Approve the job layer that decision 6 removed and the change to RES-2.
   Approve the workbench beyond P2.3 that "as many settings as possible" implies, and the SYS-7 amendment.
3. **Runner form.** A Compose service like the terminal provisioner (recommended), or a host process.
4. **Training at first.** Keep it in the MS-SWIFT web UI until L4 (recommended), or launch it from Luntu
   at once.
5. **Teacher engine.** MS-SWIFT batch inference with a safetensors teacher in the research store and an exclusive
   GPU window (recommended), with Ollama for small runs. Or Ollama only, with a new parallelism setting (G10).
6. **Knowledge publishing.** Luntu indexes into pgvector and Open WebUI reads it as external knowledge
   (recommended with G5), or researchers upload files through Open WebUI.
7. **OpenLIT.** Keep INS-1 and show job metrics only in Luntu (recommended), or send job summaries to OpenLIT.
8. **Shipped defaults.** Restore the research defaults to `false` (I1). Settle SYS-5 against the chat tools that
   ship on (I2).
9. **Licences.** KiCad (GPL-3.0) and GHDL (GPL-2.0) binaries in a loaf image need their source offers in the
   licence guide. AGPL tools stay excluded unless decided otherwise.
10. **Roles.** Reviewer, data owner and expert as Luntu roles; release approval by someone other than the
    submitter.

## 11. Sources

Read on 2026-12-17. Local checks used the pinned images and the repository at ef2c231 with the working tree.

Loaf:

- [Requirements](../specification/requirements.md), [research to-do](../proposals/llm-research-todo.md),
  [research proposal](../proposals/llm-research.md), [development record](../records/development.md) (decision
  6, 2026-12-10 to 2026-12-14), [dependencies D22–D24](../issues/dependencies.md)
- [gate.py](../../python-package/src/loaf/data/docker/swift/gate.py),
  [training.py](../../python-package/src/loaf/training.py),
  [terminal provisioner](../../python-package/src/loaf/data/docker/terminal-server/provisioner.py),
  [compose.yml](../../python-package/src/loaf/data/compose.yml), [config.ini](../../config/config.ini)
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
