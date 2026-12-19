# LLM research implementation to-do

Status: M0 done; Luntu's first version is in implementation (2026-12-18); the author test is open · account changes revised 2026-12-10, pending author review

**Target:** Ollama serves GGUF chat models to Open WebUI. MS-SWIFT with vLLM trains and evaluates safetensors research models, whose results are exported as GGUF chat models and re-evaluated in Ollama before release (author decision, 2026-12-10). MS-SWIFT is the sole primary research platform. OpenLIT is the sole supported observability dashboard. Ferry owns offline deployment, experiment orchestration, artifact provenance, promotion and rollback; upstream tools own the learning algorithms. A working prototype (M0) comes first; all other milestones follow it.

[Hub](README.md) · [Research proposal](platform.md) · [Development workflow](../../specification/development.md#workflow) · [Current research workflow](../../research.md)

This revision incorporates the architecture review into the existing P0–P4 backlog. Unchecked items describe planned work or verification. The optional research stack must not make the default lightweight deployment heavier. Implement upstream capabilities through configuration and thin integrations before considering new UI or training-framework code.

## Before implementation

- [x] Start from research baseline `df639c0`. The author directed that `main` stay unmerged.
- [x] The author approved breaking changes. Existing experiment v1/v2 contracts, clients and deployment components may be changed or rebuilt without compatibility shims.
- [ ] Update callers and documentation together when contracts change. Request separate approval for specification changes, including architecture, archive types and release gates.
- [ ] Reconcile `platform.md` with this TODO: manual application-local account administration; optional resource sharing; researcher workflow and execution isolation; static vLLM adapters initially and qualified dynamic lifecycle later; repeated, approval-gated learning.
- [ ] Agree on the first supported model/device/quantization combination, an available training GPU budget, and acceptance fixtures. Treat unsupported combinations and unverified research techniques as experimental, not advertised capabilities. Progress: the author chose Qwen2.5-0.5B-Instruct on an NVIDIA RTX 4070 Ti SUPER as the first P1 vLLM reference; quantization, training budget and fixtures remain open.
- [ ] Keep P0/P1 independently mergeable once their gates pass; P2 is the minimum usable research workbench, not a prerequisite for completing earlier qualified milestones. P3/P4 are incremental and optional.

## M0 — Working prototype

Quick prototyping first: these items make both workflows usable end to end. Everything after this section
extends the prototype. [Research requirements](../../specification/requirements.md#9-research)

- [x] **M0.1 · Two model stores.** `[models.chat.<name>]` takes a revision-pinned GGUF or a local GGUF `path`;
  `[models.research.<name>]` takes a revision-pinned safetensors repository or a local folder `path`.
  `loaf download models` fetches and imports the Hugging Face entries, `loaf import models` the local ones.
  Chat models go to `NAMESPACE-ollama` with `ollama create`, research models to `NAMESPACE-research-models`
  with `loaf-model.json`. The `research-models` backup type replaces `vllm`. Small defaults in
  `config/models.ini`; larger setups in `docs/examples/models/`.
- [x] **M0.2 · Ollama only for chat.** Remove vLLM serving for Open WebUI: the `[vllm]` settings, the `vllm` and
  `vllm-download` profiles, the inference routers, their signing key, alias grants and deployment pins.
- [x] **M0.3 · Research worker.** Build `loaf/swift` with pinned MS-SWIFT, vLLM, vLLM's GGUF plugin and the
  llama.cpp converter. `loaf research train` runs a LoRA SFT of a research model on a JSONL dataset offline
  and stores the adapter with its manifest.
- [x] **M0.4 · Export.** `loaf research export` merges the adapter into the research model's safetensors,
  converts and quantizes it to GGUF and imports it as a chat model. The research records keep the GGUF
  SHA-256 and the producing run.
- [x] **M0.5 · Re-evaluate in Ollama.** Run the training evaluation prompts against the exported chat model in
  Ollama and record both results side by side. An export without that record is not releasable.
- [x] **M0.6 · Tests.** The CPU worker test, the GPU vLLM case, the Luntu sign-in gate test and the unit tests
  pass; the full workflow ran live through the CLI on the GPU. [Verification record](../../records/verification.md)
- [x] **M0.7 · Guides and records.** Research, configuration and CLI guides with shipped sample datasets;
  development, testing and verification records.
- [x] **M0.8 · Luntu sign-in.** A sign-in gate admits to Luntu only accounts that
  `loaf research ui-account` creates; Luntu itself sits on an internal network. The author approved the
  architecture text.

**M0 gate:** On one host, a chat model answers in Open WebUI, and a research model is trained, exported,
re-evaluated in Ollama and used in Open WebUI, offline after preparation, and both stores survive backup and restore.

## M1 — MS-SWIFT owns research

[Author test](author-test.md)

- [x] **M1.1 · Export from Luntu checkpoints.** `loaf research export CHECKPOINT --as NAME` takes LoRA and full
  checkpoints below `ui/`; `train`, `evaluate` and `compare` are removed.
- [x] **M1.2 · Offline checkpoint evaluation.** EvalScope runs inside MS-SWIFT training on the dataset folder.
- [x] **M1.3 · Measurement through Ollama.** `loaf research measure` scores the served export over `research-llm`.
- [x] **M1.4 · Registration like `model import`.** The export stops chat serving only for the import (decision I12);
  Luntu and its jobs keep running.
- [x] **M1.5 · Live check on CPU.** Luntu training, export, measurement, release to one Open WebUI user and withdrawal
  (2026-12-15). [Verification record](../../records/verification.md)
- [ ] **M1.6 · [Author test](author-test.md)** on the GPU host, including the CUDA worker and the Luntu steps.

**M1 gate:** A checkpoint trained and evaluated in Luntu is exported, measured through Ollama, released to one Open
WebUI user and withdrawn again, while Luntu keeps running.

## Later milestones

The following milestones build on M0. vLLM chat serving was removed by the 2026-12-10 decision, so its
completed P1.1 items are historical and its open ones are superseded.

## P0 — Preserve live research and enforce ownership

Items marked below depend on the removed live adapter path (decision 6, 2026-12-10).

### P0.1 · Protect existing research behavior

- [x] ~~Record CLI, Docker, CPU and NVIDIA results for the reference sweep beside ordinary chats. The recorded gates include the runner build, device, model digest, runner generation, container IDs and observed deviations and tolerances. [Verification record](../../records/verification.md)~~ Superseded by decision 6 (2026-12-10): the live adapter path was removed.
- [x] ~~Preserve the live experiment workflow through the llama.cpp hook, restricted dispatcher and controller. The CPU and NVIDIA gates checked explicit per-request scales, zero global scales, refusal of unknown adapters and global mutations, cache-free results and stale runner-generation rejection.~~ Superseded by decision 6 (2026-12-10): the live adapter path was removed.
- [x] ~~Preserve experiment manifests, raw responses, per-arm measurements and missing-data reasons. The CPU gate checked `loaf research show`, raw `export` and `reproduce` on a restored run. Focused fixtures cover missing results. [Verification record](../../records/verification.md)~~ Superseded by decision 6 (2026-12-10): the live adapter path was removed.
- [x] ~~Keep the operator API and its research key internal. Removed the published controller port and bound the operator API to container loopback. `loaf research` uses Docker exec.~~ Superseded by decision 6 (2026-12-10): the live adapter path was removed.
- [x] ~~Verified concurrent ordinary streams, state protection and restored reproduction on CPU and NVIDIA with the reference fixture. Added account-scoped retry tests. [Verification record](../../records/verification.md)~~ Superseded by decision 6 (2026-12-10): the live adapter path was removed.

<a id="p02--canonical-roles-and-trusted-identity"></a>

### P0.2 · Local accounts and ownership

The loaf administrator manually sets up all accounts in Open WebUI, OpenLIT and Luntu. The earlier
Rauthy sign-in, device grants and cold restore checks are historical evidence. [Verification record](../../records/verification.md)

- [x] Remove the login service, image, Compose configuration, automatic provisioning, shared sign-in and dedicated CLI, backup and proxy integration. Recover old archives with the previous release. [Deployment upgrade](../../upgrade.md#switch-to-native-application-accounts)
- [x] Document manual account administration and recovery in Open WebUI and keep the OpenLIT dashboard limited to its native instance administrator. [Open WebUI](../../open-webui.md#accounts-and-private-chats) · [OpenLIT](../../insight.md#openlit)
- [x] ~~Keep the operator research API internal and remove account-facing access. The signed inference handoff uses authenticated native Open WebUI accounts and current vLLM grants.~~ Superseded by decision 6 (2026-12-10): the controller API was removed.
- [x] Verify two native WebUI users and an administrator, public registration denial, and private chat ownership through a simulated old-login configuration cutover. [Verification record](../../records/verification.md)
- [ ] Rehearse a complete upgrade and cold restore with one fixture carrying legacy sign-in records, WebUI chats, OpenLIT telemetry and research runs. The WebUI configuration migration and OpenLIT account checks have separate verification evidence.
- [x] ~~Qualify grant revocation and direct backend denial on the pinned live vLLM deployment.~~ Superseded: Open WebUI no longer reaches vLLM (2026-12-10). The unit checks exercise rejected signatures and grant changes. [P1.1](#p11--offline-selectable-backend)
- [x] Verify manual Luntu account provisioning and recovery before publishing it. Live: creation, password
  replacement and removal end existing sessions; recovery is a new password from `loaf research ui-account`.
  Researcher workspaces remain open in [P2.2](#p22--research-execution-and-webui-isolation).

### P0.3 · Prove the privacy boundary

- [x] Restrict the OpenLIT dashboard and APIs to authorized administrators. Keep the telemetry stores on internal networks. [Insight setup](../../insight.md#openlit)
- [ ] Deny direct untrusted access to MS-SWIFT and its job and artifact interfaces when the P2 execution boundary is added.
- [x] Preserve own-chat access through Open WebUI. Provide a narrow owner-scoped metrics endpoint only if required. Do not expose OpenLIT directly to ordinary users until organization membership, ingestion routing, storage, queries and exports have been qualified on the exact deployed edition. Accounts open and list only their own chats in the previously qualified native sign-in mode. OpenLIT stays limited to `admin`, and no owner-scoped metrics endpoint is currently required. [Verification record](../../records/verification.md)
- [ ] Qualify the local account boundary across chats, traces, datasets, runs, downloads, aliases, cancellation and exports. Check guessed IDs, private listings, direct backend access and revoked sessions as each surface becomes available.
- [x] Limit Ferry's WebUI chat traces to operational metadata and pseudonymous account IDs. Remove the global switches that exported prompts, answers or raw account IDs. [Chat traces](../../insight.md#chat-traces)
- [ ] Define separate consent for learning and redact secrets and personal data before training export. Define access, retention, deletion and backup handling for chats, feedback, traces, datasets and derived adapters. Explain that removing a training example requires revocation or retraining when policy requires removal of its influence from existing weights. Define a local consent record tied to the owning account and verify current consent at export. Deny export if consent is missing, ambiguous or withdrawn.

### P0.4 · Organizational groups and resource ACLs

- [ ] Prepare the ownership schema now for optional group ACLs on approved model aliases, adapters, datasets, knowledge bases, experiments and reports. Default to private owner access. Do not duplicate the three roles as groups. Review the reserved research grants schema before using it with local account and group IDs.
- [ ] Define how the loaf administrator assigns groups for optional collaboration. Use stable application-local or Ferry resource group IDs and verify that renames and membership changes preserve authorization.
- [ ] Define actions such as read/use, submit, modify, share and release; require both an appropriate role and resource authorization. A project group never implicitly grants access to members' private chat histories, raw telemetry or feedback. Preserve private ownership even for employees sharing multiple groups.
- [ ] Qualify each pinned application’s local group enforcement before using it for shared resources. Keep sharing disabled where equivalent enforcement cannot be verified.
- [ ] Before enabling shared resources, implement and test group ACLs on list/read/write/export/inference and queued jobs, including overlapping membership, revocation, unauthorized sharing and backup/restore. P0/P1 can operate with private resources while group sharing is disabled; the group data model must be ready before artifact contracts stabilize.

**P0 gate:** Existing research baseline remains valid; all identity and privacy tests pass; no unprotected backend path; application-local accounts and ownership contract documented. Group sharing remains disabled until its own tests pass.

## P0–P1 — Retire Langfuse and qualify OpenLIT

- [x] **OBS.1 · Inventory and preserve.** Closed by the author's decision to remove Langfuse without an archive; the inventory below records what was discarded. Account for historical experiments, items/datasets, margins and scores, prompt revisions, annotations, links, volumes, images, secrets and client configuration. Export through supported interfaces into a restricted portable archive with provenance, IDs, counts, checksums and missing measurements; also retain a cold backup. Restore using the pinned legacy stack in a disposable namespace and compare representative trace, score and run records. Keep restricted recovery instructions. Progress: the deployed default namespace holds four metadata-only chat events and no experiments, datasets, scores, prompts or annotations; the author waived archiving. [Verification record](../../records/verification.md)
- [ ] **OBS.2 · Qualify offline.** Pin the OpenLIT release and verify chat/research OTLP, runner/GPU metrics, dashboards and delivery counters without network access. Exercise feedback, prompt versions, evaluation and comparison using a local judge where supported. Document exact feature gaps and authoritative local-run fallback. Verify the admin-only boundary before importing sensitive data.
- [x] **OBS.3 · Reconcile.** ~~The CPU research gate matches OpenLIT's 18 items and margins with the local records, checks the admin-only dashboard boundary and the delivery loss in `loaf status` while OpenLIT is stopped.~~ Superseded by decision 6 (2026-12-10): the research records left with the removed controller. [Verification record](../../records/verification.md) Scope: Reconcile OpenLIT's IDs, session/run/item counts, errors, per-arm outcomes and margins with local records; dual delivery to Langfuse is no longer possible. Preserve raw score, baseline, tolerance, provenance and missing reason in research show/export; send only truthful supported aggregates to OpenLIT. Confirm authorization. With OpenLIT stopped, verify chat, research records and bounded telemetry retry behavior; expose delivery loss in `loaf status`.
- [x] **OBS.4 · Ship OpenLIT by default.** Disable Langfuse in the shipped settings after the reference sweep, dual-delivery reconciliation and cold archive restore pass. Keep opt-in legacy recovery for migration.
- [x] **OBS.4 · Complete cutover.** Done 2026-12-06 without the rollback rehearsal, at the author's direction; the default deployment's Langfuse volumes and credentials are removed. [Verification record](../../records/verification.md) Original scope: Rehearse rollback on the migration deployment and qualify its required workflows before removing Langfuse-specific runtime services, Compose, login client, ports/proxy, initialization and credentials, image build/patch, unused networks/volumes, native archive selection, OTLP attributes and score relay. Retire deployed credentials and volumes only with operator approval and verified archival. [Migration runbook](../../insight.md)
- [x] **OBS.5 · Follow all entry points.** Update `insight.py`, `login.py`, `config.py`, `deployment.py`, `cli.py`, `transfer.py`, integration templates, Compose overlays, package/image manifests, `collector.py`, `otlp.py`, chat trace filter and both settings defaults. Test `loaf setup`, `build`, `download`, `run`, `stop`, `status`, `backup`, `restore` and reverse-proxy generation with telemetry enabled and disabled. Restore OpenLIT and research data into a fresh namespace. Every listed entry point now names only OpenLIT. The unit suite covers settings, plans, secrets, backup types and proxy generation with telemetry on and off; the research gate ran setup, download, run, stop, status and an OpenLIT and research restore into a fresh namespace, and the default deployment was rebuilt. [Verification record](../../records/verification.md)
- [ ] **OBS.6 · Correlate and measure.** Link trace/session, opaque tenant, base identity/digest, backend/runner generation, adapter version/digest, train/eval/experiment IDs, dataset digest, prompt version and release ID on appropriate spans/records. Keep metric labels bounded and free of prompts/secrets. Track latency, queue, throughput, tokens, errors, GPU resources and evaluation summaries. Compare idle RAM/CPU, storage growth, startup, backup size, delivery loss and operational effort before and after the migration on a fixed workload.
- [ ] **OBS.7 · Preserve researcher visibility.** Identify features lost with Langfuse (including dataset-linked comparisons) and map them to MS-SWIFT/EvalScope or the P2 scoped comparison/report workflow. Keep run records authoritative; an unavailable dashboard must not disable verification or promotion. Do not add a second mandatory dashboard to close a minor UI gap.

**OBS gate:** Verified legacy archive restoration, telemetry reconciliation, rollback rehearsal, privacy enforcement and preservation of required experiment/evaluation workflows. If a necessary workflow has no qualified replacement, defer final removal rather than silently lose it.

[Proposal §5](platform.md#5-requirements)

## P1 — Shared-base inference and artifact ownership

### P1.1 · Offline-selectable backend

- [x] Add optional vLLM deployment using current CLI/configuration/lifecycle patterns. Keep Ollama default, including CPU, NVIDIA and the existing AMD support status. Pin CUDA-first vLLM image and local HF/safetensors checkpoint; qualify ROCm/CPU separately. Fail early for unsupported device, representation or adapter combinations. Done: `[vllm]`, `loaf download vllm` and the `vllm` service serve the digest-pinned vLLM 0.34.0 image with a commit-pinned safetensors checkpoint; `--cpu` and ROCm are refused before any change, and a checkpoint without safetensors fails its download. Adapter checks follow with the static adapters. The `vllm` archive type backs up the checkpoints, with the vLLM image in `images`. vLLM · [Verification record](../../records/verification.md)
- [x] Serve only configured static adapter pins from read-only mounts and activate changes through a controlled restart. Expose the per-batch LoRA limit, CPU adapter cache size and rank. `loaf download vllm` validates the PEFT configuration and weights against the staged base and records their SHA-256 digests. The server verifies those digests at startup. Runtime adapter updates are disabled and the signed router exposes only model listing and completions. Static adapters
- [x] Default to one backend per recognized base in the managed Ollama and vLLM catalogue. `run` and `restart` deny duplicate selections unless an administrator opts in. Allow operators to select the vLLM device and memory share explicitly. The default denial and simultaneous GPU residency of Qwen GGUF in Ollama and Qwen safetensors in vLLM passed on one GPU. Placement · [Verification record](../../records/verification.md)
- [x] Apply the configured Ollama catalogue to the direct WebUI connection when vLLM is enabled. Verified that the former Qwen Ollama model stayed installed while WebUI lists and generation exposed only the configured Ollama model and the separate vLLM checkpoint. [Verification record](../../records/verification.md)
- [x] ~~Qualify separate device placement on a multi-GPU host.~~ Superseded 2026-12-10. Compose renders separate CUDA assignments, and physical dual-device operation is still unverified. Mirrored GGUF lineage currently comes from the operator's model entry.
- [x] ~~Requalify the signed gateway and exact vLLM alias grants with native Open WebUI accounts.~~ Superseded 2026-12-10. Verify denied requests, grant revocation and deployment pin checks. The previous qualification used the shared login service. [Verification record](../../records/verification.md)
- Gateway-controlled prefix-cache salting is reserved for [future functionality](../../specification/todo.md#future-functionality).
- [x] Demonstrate two accounts using distinct conventional LoRAs on one base, then qualify ten registered aliases. The signed gateway denied cross-account requests. Streaming, restart, pin rollback, mixed scheduler batches, bounded CPU eviction/reload, and adapter-specific prefix reuse passed. The three-mode CUDA benchmark and the ten-account workload recorded timing, errors and memory. The ten-account fixture used the two approved adapters and eight distinct weight variants, with four concurrent requests. Arbitrary simultaneous adapter composition remains a separate llama.cpp research workflow. [Verification record](../../records/verification.md)

### P1.2 · Validate and publish versioned artifacts

- [x] Define canonical base manifests with HF revision, shard hashes, config, tokenizer, chat template and quantization lineage. Distinguish GGUF from safetensors digests; record conversion tool/version and qualification. Done for the MS-SWIFT path: `loaf-model.json` holds the source, revision and the size and SHA-256 of every file of a research model, which the worker verifies before use; `export-manifest.json` keeps the GGUF digest, quantization, base revision, adapter manifest digest, llama.cpp commit and tool versions; `research compare` records the qualification on Ollama. [Research](../../research.md#export-a-checkpoint)
- [ ] Use content-addressed, versioned models, adapters, datasets and runs with owner, optional ACL and provenance. For conventional PEFT LoRA validate safetensors, base revision, target modules, tensor names/shapes/dtypes, finite values, rank/alpha, resource limits, licensing and digests before staging. Reject arbitrary paths, Python/pickle artifacts and unreviewed remote code. Reuse GGUF validation and record cross-runtime margin comparisons for converted compatible adapters.
- [ ] Mount bases/approved artifacts read-only for serving; give candidate workers only scoped inputs and output storage. Journal promotion, atomically update tenant/base active-version pointers and retain last-known-good. Prevent deletion of referenced artifacts. Verify interrupted publication and rollback. Maintain a capability registry keyed by backend/model/device/version and consult it for jobs and publishing. Distinguish conventional LoRA, other adapters, full checkpoints, prompt artifacts and memory changes; not all can share a vLLM base.
- [ ] Provide opt-in tenant-scoped personal memory/RAG for preferences and changing facts via existing paths where possible; exercise retrieval isolation and deletion. Use it as a cheaper baseline before weight adaptation.
- [ ] Back up and transfer approved models, adapters, run records, ownership/ACLs and activation metadata, with configuration and secrets under restricted access. Verify checksums, isolation, partial-restore rollback and deterministic selection offline.

**P1 gate:** Optional vLLM is operational on a qualified configuration; at least two users share one resident base with independently verified adapter routing; no ownership leakage; static activation/rollback and offline restore pass; Ollama remains unaffected.

[Proposal §2](platform.md#2-services-and-how-they-work) · [Transfer guide](../../transfer.md)

## P2 — MS-SWIFT research MVP and controlled promotion

### P2.1 · Jobs and offline training

- [ ] Package optional, manually started MS-SWIFT with pinned dependencies (its command line, used by Luntu's runner) and pinned EvalScope. Stage images, wheels, HF files, adapters, datasets, benchmark fixtures, tokenizers/templates, evaluation assets and license notices on connected preparation host. Disable downloads and external telemetry during offline operation. Verify a fresh disconnected restore and run. Keep serving-only deployments free of training dependencies.
- [ ] ~~Extend the current controller with versioned declarative jobs: owner, typed engine/method/parameters, content digests, consent, seed, resource budget, evaluation suite and publication target. Resolve via reviewed recipes to fixed argument vectors; do not evaluate arbitrary user-supplied shell/Python in the managed path. Use a persistent serialized queue and constrained worker or trusted external launcher. Enforce time/GPU/CPU/RAM/disk limits, read-only inputs, disabled network and cancellation. Do not mount Docker socket or give launcher privilege to UI/controller.~~ Superseded by decision 6 (2026-12-10): the controller was removed, so a job layer needs a new design.
- [ ] Persist submissions, state changes, exit status, resolved arguments, software/image versions, hardware/device, seed, dataset splits, tokenizer/template, logs, metrics, raw evaluation outcomes and output hashes. Test idempotent retries, cancellation, limits and worker/controller restart. Distinguish live `new-request` observations, replay, chat traces and training observations. Store TensorBoard-compatible logs by run ID; emit summary OTLP by default.
- [ ] Schedule training according to configured GPU availability and reserve serving resources. If simultaneous serving and training do not fit, fail admission or use an explicitly approved maintenance window; do not silently evict the resident production model. Record queue/admission and actual resource consumption.

### P2.2 · Research execution and WebUI isolation

- [ ] Review the pinned upstream WebUI and its arbitrary-command execution warning. Treat the native Gradio interface as a code-capable environment, not a safe shared multi-tenant form. Verify manually administered accounts and qualify execution isolation separately. Never expose an unrestricted shared MS-SWIFT process to the company network.
- [ ] Prefer controlled recipes executed through the managed job API for ordinary researchers. If the full native UI is offered, provide on-demand isolated workspaces per researcher (or explicitly approved collaboration trust boundary) with an authenticated access proxy; otherwise limit it to trusted operators in an isolated environment. No requirement for a permanently loaded model per workspace.
- [ ] Restrict workspace mounts to approved read-only bases, authorized datasets and scoped scratch/output; deny other tenants' paths, production credentials, active-adapter write access, host devices beyond assigned GPU, container runtime socket and unrestricted network. Use non-root workers, dropped capabilities, appropriate sandboxing and quotas. Document the isolation threat model; use stronger isolation if researchers are not mutually trusted or container boundaries are insufficient.
- [ ] Apply GPU/time/disk/CPU/RAM quotas and admission control to UI-launched work as well as controller jobs. A Gradio launch must not bypass job limits or obtain release privileges. Direct UI jobs remain experimental until imported through a scoped path with equivalent provenance, validation, evaluation and approval. Do not allow direct artifact activation from UI.
- [ ] Test workspace A/B cross-access, forged workspace IDs, role revocation, filesystem traversal/symlinks, attempts to reach host credentials/serving paths or bypass budgets, concurrent sessions and cleanup. Deny shared direct access if isolation cannot be qualified. Ensure ordinary chat survives a research workspace failure.

### P2.3 · Research recipe catalog and no-code usability

Note: on 2026-12-18 the author decided to build Luntu, loaf's research UI, and to use MS-SWIFT only as a command-line tool; see [Luntu](luntu.md). The items below are unchanged.

- [ ] Establish a small version-controlled catalog of reusable, objective-oriented recipes. Use existing MS-SWIFT GUI, CLI configs and documentation where adequate. Add only a thin authenticated form or catalog launcher if the upstream UI cannot safely select/configure approved recipes. Do not fork the upstream GUI or build a general-purpose research workbench by default.
- [ ] For every supported recipe provide plain-language purpose, appropriate/not-appropriate use, model/backend/device capability requirements, dataset schema and example, validated defaults, bounded adjustable fields, estimated GPU memory/runtime/GPU-hours (measured or explicitly estimated), required controls and evaluation suite, output artifact type and deployment compatibility. Record recipe ID/version in the run manifest.
- [ ] Qualify the precise WebUI/CLI coverage on the pinned version; expose only supported options. Mark unsupported or experimental methods explicitly. Advanced hyperparameters and full research interfaces are optional, not prerequisites for routine tasks.
- [ ] Provide dataset preparation/import and validation with understandable errors, a sample dataset, preflight resource estimate, job progress/logs, cancellation and results. A researcher must not need to implement Python training code, reward code or manually construct shell commands to use a supported recipe.
- [ ] Add reusable plugins for domain-specific verification once, then expose them as approved configurable fixtures (compiler, unit tests, schema/tool outcomes; simulation where a validated environment exists). Keep plugin development and review separate from routine recipe execution.

| Recipe ID | Objective / method | Earliest phase | Output |
| --- | --- | --- | --- |
| `knowledge-adaptation` | Curated Q&A or demonstrations; SFT + QLoRA | P2 | Candidate LoRA |
| `feedback-adaptation` | Learn from opted-in corrections; SFT + LoRA | P2 | Candidate LoRA |
| `adapter-comparison` | Compare base, current and candidate on identical fixtures | P2 | Evaluation report |
| `model-regression` | General retention and engineering regression | P2 | Evaluation report |
| `prompt-optimization` | DSPy/GEPA with reviewed objective and budget | P2, optional | Versioned prompt/program |
| `preference-adaptation` | DPO/SimPO with curated preference pairs | P3 | Qualified candidate |
| `engineering-reasoning` | GRPO/RLVR using validated verifiers | P3 | Qualified candidate |
| `representation-adaptation` | ReFT on a qualified model/runtime | P3 | Research artifact |
| `experience-internalization` | Bounded SEAL-inspired learning | P4 | Candidate LoRA |
| `targeted-knowledge-edit` | EasyEdit method-specific experiment | P4, optional | Research artifact |

Specialist tools remain isolated job integrations, not competing primary research platforms. A catalog entry becomes supported only after its method and output format pass qualification.

### P2.4 · Candidate workflow and release gate

- [ ] Accept opt-in corrections and validated outcomes only. Record consent, source, owner and provenance. Redact and deduplicate, then freeze disjoint train/validation/held-out splits by digest; check for leakage across derived examples. Verify synthetic examples using authoritative references or tests. Start with SFT + LoRA/QLoRA and compare unchanged base, current adapter, memory/RAG and bounded test-time scaling. Add episodic Reflexion and pinned DSPy/GEPA when useful.
- [ ] Implement local engineering fixtures for compilation, unit tests, schemas/tools and retention. Run generated code in a resource-limited sandbox without secrets, host mounts or network. Qualify a pinned MMLU-Pro general-regression fixture using EvalScope or isolated runner. Treat local model judges and human feedback as secondary evidence where objective tests exist.
- [ ] Evaluate against the intended serving backend, quantization and actual adapter artifact. Freeze prompts, sampling/runtime settings and seeds. Record task success, pass@k, OOD outcomes, sample counts, item failures, missing reasons and uncertainty. Measure backward/forward transfer and average forgetting using a predefined task-by-training-stage matrix with untrained baselines. Missing required evidence fails the gate.
- [ ] Measure training duration, GPU-hours, peak VRAM, samples/tokens, inference cost and improvement per GPU-hour and engineering hour. Record absolute measurements as well as candidate-vs-baseline changes.
- [ ] Calibrate target improvement, regression and resource thresholds against fixture size, uncertainty and hardware; numerical proposal thresholds remain illustrative until calibrated. Require no critical regression or isolation failure, valid artifact/manifest, independent evaluation, human approval and successful rollback rehearsal. Record release approver, active pointer, post-release quality/resource observations and last-known-good rollback. Researcher submits candidate; authorized admin approves production publication. Prefer separate submitter and approver.
- [ ] Demonstrate an offline end-to-end correction → dataset → QLoRA → held-out evaluation → approved export → serving → promotion → rollback workflow in a fresh namespace; rejected candidates must leave the active version unchanged.

### P2.5 · Researcher-facing comparison and experiment reporting

- [ ] Provide owner- or ACL-scoped run listing and comparison using upstream plots/logs and existing Ferry records. Present baseline/current/candidate side by side under the same evaluation suite. If upstream UI cannot supply this securely, generate portable HTML/Markdown reports from authoritative manifests and logs; serve/download only through checked ownership. Escape untrusted model output and avoid embedding raw secrets or unrelated tenant traces.
- [ ] Show training progress, target-task improvement, general regressions, per-item failures/missing metrics, held-out split identity, cost/VRAM, inference performance, method/model/adapter compatibility, release-gate outcome and current promotion state. Link to exact run/artifact digests, logs and evaluation records. Raw OpenLIT remains administrator-only.
- [ ] Ensure reports remain reproducible and usable when OpenLIT is down. Export a machine-readable comparison and preserve local TensorBoard-compatible logs; no additional mandatory observability stack.
- [ ] Test scoped comparisons, report download, search/list, ACL revocation and sanitized content with at least two researchers. Researcher must not need raw telemetry privileges to evaluate their own experiments.

**P2 gate — mandatory usability acceptance:** An engineer with no Python/ML-framework experience, using the documented supported workflow, can select an objective and prepared dataset, start an approved recipe, follow progress, compare candidate against baseline and submit the artifact for approval without custom code. Record a representative usability walkthrough, actual time/steps and friction points. Also require isolated job/UI execution, budget enforcement, release rejection/rollback, fresh offline restore and researcher-scoped comparison. If the native UI is unsuitable, deliver the minimal safe recipe launcher/report workflow before marking P2 complete.

[Proposal §5](platform.md#5-requirements)

## P3 — Qualify additional methods independently

### P3.1 · Adaptation and evaluation methods

- [ ] Add pinned recipes and comparable controls for DPO/SimPO, GRPO/RLVR with deterministic sandboxed rewards, and bounded GKD/distillation with explicit teacher/student resources. Qualify GRPO before GSPO/DAPO. Record rollout/update counts, verifier duration, generated tokens and worker residency.
- [ ] Compare DoRA, LoRA+/RS-LoRA/LoRA-GA, GaLore/Q-GaLore and ReFT where upstream, device and model support are verified. Test PiSSA on a qualified PEFT stack. Qualify LoRA merge/export while retaining original adapters. Keep ACE/TextGrad and bounded parameter sweeps conditional on a specific evaluation need.
- [ ] Qualify every output format for the intended runtime; ReFT, full-weight updates and nonstandard adapters cannot be assumed compatible with vLLM multi-LoRA. Keep unsupported results in research-only storage. Record any separate base-model allocation required.
- [ ] Pin offline LiveCodeBench and a bounded SWE-bench subset with tooling snapshots; add GPQA for relevant reasoning regression. Measure KL only with comparable logits; define ECE confidence/target/binning before use. Reject or defer methods without measured improvement or a documented complementary benefit within budget.
- [ ] Add each qualified method to the recipe catalog with a reproducible example, supported parameters, estimated/measured resources and corresponding report. Review engineering usefulness and actual expense before expanding support; prioritize reusable plugins/configuration over new algorithm implementations.

### P3.2 · Dynamic adapter lifecycle (after static serving qualification)

- [ ] Qualify the pinned vLLM runtime load/unload capability in a disconnected test environment. Keep runtime management inaccessible to users; only a trusted controller or management service may activate validated, locally stored, immutable adapter versions. Disable remote resolvers and disallow arbitrary paths. If the pinned release cannot meet the security or concurrency contract, retain controlled restart and document the limitation.
- [ ] Load a distinct immutable version alias, validate readiness, then atomically switch the tenant/base active pointer. Pin in-flight requests to the old version and drain before eviction/unload; never overwrite a live alias in place. Serialize conflicting activations, preserve last-known-good and reconcile registry/runtime state after crash or restart.
- [ ] Verify activation, failed loading, partial publication, concurrent request routing, rollback and eviction with two unrelated active accounts. Unrelated requests must continue without a base-model reload or access to the candidate. A rejected or incompatible version must not change the active pointer. Retain static restart recovery as an operator fallback.
- [ ] Measure dynamic activation latency, cache pressure, CPU/GPU memory, throughput/latency impact and maximum supported adapter concurrency. Document runtime limits and unsupported cases rather than claiming unlimited hot swapping.

**P3 gate:** Each method and adapter lifecycle capability is independently qualified and discoverable via the catalog; unsupported methods remain disabled. No regression in shared serving, privacy or P2 usability.

[Proposal §6](platform.md#6-later-proposals)

## P4 — Optional isolated advanced research and repeated learning

### P4.1 · SEAL-inspired and original SEAL experiments

- [ ] After the P2 workflow is proven, accept model-proposed examples and bounded learning directives through the validated job schema only. Train an isolated SEAL-inspired candidate using MS-SWIFT; label it accurately, not as reproduction of original SEAL. Compare curated supervised learning and memory/RAG controls.
- [ ] Separately reproduce original 2025 SEAL on a compatible small model in a pinned worker; measure downstream adaptation reward, verifier cost and repeatability before integration. Consider STaR with independently verified rationales and SDPO only after its implementation and compatibility have been verified.
- [ ] Keep new research techniques as leads until source, license, code, architecture, compute and evaluation are verified. Do not implement paper algorithms from scratch merely to increase the supported-method count.

### P4.2 · Repeatable personal learning lifecycle

- [ ] Define explicit per-account opt-in, allowed experience sources and configurable triggers: manual request, minimum approved corrections or an authorized maintenance schedule. Default to disabled; do not train on arbitrary chat history. Recheck consent, ownership, authorization and available budget at each cycle and before publication.
- [ ] Keep a lineage ledger for feedback consumption, dataset versions, prior active versions and learning-cycle IDs. Prevent duplicate processing/retraining of the same feedback unless a documented replay policy requires it. Freeze and validate data, guard against prompt/data poisoning, maintain independent held-out regression fixtures and preserve historical baselines.
- [ ] Generate a bounded candidate, train in isolated worker, compare against base/current adapter and cheaper alternatives, evaluate forgetting/transfer and cost, then submit for human approval. Enforce per-account quotas, maximum cycle count/duration/GPU-hours, minimum improvement, regression and stopping conditions. Stop repeated unsuccessful cycles; record reasons. No autonomous release or mutation of shared base weights.
- [ ] Activate only through the approved artifact lifecycle (dynamic if P3.2 is qualified; otherwise controlled restart). Monitor agreed post-release outcomes; permit pause, rejection, rollback and disablement. Preserve ownership and approval history across restart/restore.
- [ ] Demonstrate at least two successive learning cycles for one account with independently held-out tasks and another concurrently served account as isolation control. Exercise duplicate feedback, withdrawn consent, budget exhaustion, failed evaluation and rollback. Measure cumulative utility, forgetting and cost, not just first-cycle gain.

### P4.3 · Advanced manipulation and continual-learning research

- [ ] Introduce specialist jobs only for a concrete experiment: EasyEdit (ROME, MEMIT, WISE, AlphaEdit); NNsight/TransformerLens (activation/representation interventions, causal tracing); MergeKit (Task Arithmetic, TIES, DARE, DELLA, SLERP). Use pinned isolated workers, the same job/report envelope and appropriate baseline controls. Do not imply conventional LoRA serving compatibility for their outputs.
- [ ] Measure edit locality, generality, retention and resource cost; use CKA only with compatible activations and a defined protocol. Qualify each artifact against its intended inference backend before publication. Keep advanced model editing, interventions and merges research-only until independently proven.
- [ ] Verify continual-learning benchmark identities, snapshots, licensing and reproducibility. Keep proposal methods marked Later/Defer and unverified research out of the supported capability registry. Reuse release gates and recipe/report contracts rather than introducing a second primary platform.
- [ ] Ensure research jobs cannot modify Ferry source, serving global weights, approval policy or production infrastructure. Autonomous learning may propose candidates, never grant itself additional permissions or publish releases.

**P4 gate:** Optional capabilities are isolated and independently reproducible; repeated learning is demonstrably useful under declared budget, retention and privacy constraints. P4 must not block merging or releasing already qualified earlier phases.

[Later proposals](platform.md#6-later-proposals)

## Handoff for each phase

- [ ] Update README, owning CLI/configuration/Open WebUI/insight/research/launcher/models/transfer/upgrade/troubleshooting/release guides, recipes and examples. Document canonical roles, ACLs, qualified backend/model/device combinations, offline assets/licensing, archive access and deletion and operator recovery. Preserve dated verification records as historical evidence. Request approval for relevant specification edits.
- [ ] Execute documentation checks and applicable `loaf test --badges` suites in disposable non-default namespaces; clean up afterwards. Verify exact installed artifacts/release bundles on a disconnected destination and test supported optional-service combinations. Record commit, image/model digests, requirements, outcomes, skips with reasons and follow-up checks with timestamps.
- [ ] Perform independent audit under the development workflow; resolve or explicitly record findings before release. Do not mark a gate complete based on documentation or mocked success alone. Record measured resource impact and deviations from approved requirements.

[Testing](../../specification/testing.md) · [Development workflow](../../specification/development.md) · [Verification record](../../records/verification.md)

## Reference and scope

- Upstream [MS-SWIFT WebUI documentation](https://swift.readthedocs.io/en/latest/GetStarted/Web-UI.html), [MS-SWIFT source](https://github.com/modelscope/ms-swift) and [vLLM LoRA documentation](https://docs.vllm.ai/en/latest/features/lora.html): recheck against pinned versions during qualification.
- [Open WebUI](https://github.com/open-webui/open-webui), [OpenLIT](https://github.com/openlit/openlit) and [MS-SWIFT](https://github.com/modelscope/ms-swift): qualify manual account lifecycle and access enforcement in the pinned editions.
- Revised from the [branch TODO](https://github.com/lfech/local-ai-ferry/blob/llm-research/docs/proposals/llm-research-todo.md) retrieved on 2026-12-05 and the subsequent architecture review. The [verification record](../../records/verification.md) holds implementation evidence for completed checks.
