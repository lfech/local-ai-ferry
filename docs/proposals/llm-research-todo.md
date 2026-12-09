# LLM research implementation to-do

Status: implementation started · 2026-12-06

**Target:** vLLM is the main chat engine on NVIDIA GPUs and serves one shared safetensors base with its LoRAs; MS-SWIFT trains on the same files. Ollama stays for other models and other hosts (author decision, 2026-12-06). MS-SWIFT is the sole primary research platform. OpenLIT is the sole supported observability dashboard. Ferry owns identity, authorization, offline deployment, experiment orchestration, artifact provenance, promotion and rollback; upstream tools own the learning algorithms.

[Research proposal](llm-research.md) · [Development workflow](../specification/development.md#workflow) · [Current research workflow](../research.md)

This revision incorporates the architecture review into the existing P0–P4 backlog. Unchecked items describe planned work or verification. The optional research stack must not make the default lightweight deployment heavier. Implement upstream capabilities through configuration and thin integrations before considering new UI or training-framework code.

## Before implementation

- [x] Start from research baseline `df639c0`. The author directed that `main` stay unmerged.
- [x] The author approved breaking changes. Existing experiment v1/v2 contracts, clients and deployment components may be changed or rebuilt without compatibility shims.
- [ ] Update callers and documentation together when contracts change. Request separate approval for specification changes, including architecture, archive types and release gates.
- [ ] Reconcile `llm-research.md` with this TODO: canonical additive roles `user`, `researcher`, `admin`; optional organizational groups; researcher workflow and execution isolation; static vLLM adapters initially and qualified dynamic lifecycle later; repeated, approval-gated learning.
- [ ] Agree on the first supported model/device/quantization combination, an available training GPU budget, and acceptance fixtures. Treat unsupported combinations and unverified research techniques as experimental, not advertised capabilities. Progress: the author chose Qwen2.5-0.5B-Instruct on an NVIDIA RTX 4070 Ti SUPER as the first P1 vLLM reference; quantization, training budget and fixtures remain open.
- [ ] Keep P0/P1 independently mergeable once their gates pass; P2 is the minimum usable research workbench, not a prerequisite for completing earlier qualified milestones. P3/P4 are incremental and optional.

## P0 — Preserve live research and enforce ownership

### P0.1 · Protect existing research behavior

- [x] Record CLI, Docker, CPU and NVIDIA results for the reference sweep beside ordinary chats. The recorded gates include the runner build, device, model digest, runner generation, container IDs and observed deviations and tolerances. [Verification record](../records/verification.md)
- [x] Preserve the live experiment workflow through the llama.cpp hook, restricted dispatcher and controller. The CPU and NVIDIA gates checked explicit per-request scales, zero global scales, refusal of unknown adapters and global mutations, cache-free results and stale runner-generation rejection.
- [x] Preserve experiment manifests, raw responses, per-arm measurements and missing-data reasons. The CPU gate checked `loaf research show`, raw `export` and `reproduce` on a restored run. Focused fixtures cover missing results. [Verification record](../records/verification.md)
- [x] Keep the operator API and its research key internal. Removed the published controller port and bound the operator API to container loopback. `loaf research` uses Docker exec.
- [x] Verified concurrent ordinary streams, state protection and restored reproduction on CPU and NVIDIA with the reference fixture. Added account-scoped retry tests. [Verification record](../records/verification.md)

### P0.2 · Canonical roles and trusted identity

- [x] Provision the three Ferry application roles `user`, `researcher` and `admin` in Rauthy's bootstrap. Rauthy retains its separate `rauthy_admin` role for IdP administration.
- [x] Add an opt-in researcher API for operator-staged experiments. Rauthy verifies live grants, and the controller scopes listings, writes, retries, cancellation and exports to the token issuer and subject. Historical runs remain under operator access. [Research account API](../research.md#account-api)
- [x] Keep runner loading, reloading and shared operation qualifications under operator control. Account experiments measure an already loaded runner and export only their own manifest, recipe, environment and results.
- [x] Complete Rauthy device authorization and polling for `user`, `researcher`, and `user` + `researcher`. Only the tokens carrying `researcher` passed the controller's account authorization.
- [x] Qualify token claims, scopes and role synchronization on restored deployments and verify live Open WebUI sign-in for overlapping grants. A cold `loaf` restore of login data kept accounts, grants and opaque owners, and issued tokens stayed valid. `tests/test_docker_login.py` covers overlapping WebUI grants. [Verification record](../records/verification.md)
- [x] Apply additive grants at sign-in to the current WebUI, OpenLIT and research services. WebUI requires `user` from the first sign-in and grants native administration to `user` + `admin`. OpenLIT requires `admin`. The research account API requires `researcher`. [WebUI role mapping](../open-webui.md#one-sign-in-through-the-login-service)
- [x] Validate access tokens at the authorization boundary: trusted issuer/discovery/JWKS, signature, audience, expiry and expected token type. Fail closed on ambiguous, absent or invalid grants. Map `(issuer, sub)` to an opaque local tenant identifier; email is not the ownership key. Define revocation/refresh behavior for both active sessions and queued jobs. Each service checks issuer, client audience, token type and expiry, then validates the token and current grants through Rauthy's user-info endpoint. The research API and router share one opaque account ID. [Account identity and revocation](../open-webui.md#account-identity-and-revocation)
- [x] Qualify the pinned Open WebUI OAuth role mapping with Rauthy. Tested first sign-in, overlapping grants, denied research-only and admin-only grants, private chat IDs and listing, denied global export, live revocation, login outage and cold restore. Sessions have a 30-minute upper bound.
- [x] Qualify standalone login modes against the complete ownership boundary. Without Rauthy, WebUI accounts keep private chats from administrators, and sign-up closes after the first administrator. The account API and router require the login service. Single-user mode (`[webui] auth = false`) remains an explicitly unprotected local mode. [Accounts and private chats](../open-webui.md#accounts-and-private-chats)
- [x] Verify Open WebUI's signed inference identity handoff with two Rauthy accounts through model listing and streaming. Derive the opaque identity from the authenticated issuer and subject. Reserve the identity header and scope assertions to the internal origin, method and request target.
- [x] Route login-enabled WebUI access to the bundled Ollama service through the authenticated router. Keep WebUI off the Ollama networks and filter listing and inference to the shared aliases selected in `models.ini`. [Verification record](../records/verification.md)
- [ ] Enforce private alias ownership as those aliases are introduced. Apply the same authenticated ownership boundary to datasets, downloads, exports and promotion.
- [x] Migrate verified legacy `ferry_`-prefixed assignments under backup, if present, then remove them. Align claims, bootstrap, configuration, Compose, tests, client mappings, proposal and operator documentation. Reject obsolete grants at runtime after migration. No Ferry release provisioned prefixed roles: the baseline bootstrap already used `admin` and `user`, and Rauthy reconciles the bootstrap roles on start. Prefixed grants confer nothing.
- [x] Remove or protect direct routes, local passwords and shared service credentials that would otherwise bypass application authorization. Published ports each enforce their own sign-in, Ollama stays unpublished and, with Rauthy, reachable only through the router and the trusted research controller. OpenLIT's published default password is replaced by a generated deployment password. [Verification record](../records/verification.md)

| Permission | `user` | `researcher` | `admin` |
| --- | --- | --- | --- |
| Ordinary chat / approved model selection | Own and authorized shared aliases | — | — |
| Submit opt-in learning feedback | Own | — | — |
| Select an already approved personal adapter | Own | — | — |
| Execute approved experiments / train candidates | — | Own or ACL-authorized scope | — |
| Inspect research results / propose a release | — | Own or ACL-authorized scope | Release review within authorized scope |
| Approve, publish or roll back production artifacts | — | — | Explicit, audited release action |
| Manage infrastructure and policy | — | — | Explicit service-specific administration |
| Raw OpenLIT dashboard and deployment telemetry | — | — | Explicit privileged access, audited |
| Scoped personal metrics, if exposed | Own | Own/authorized research summaries | Authorized operational aggregates |

A dash means no grant from that role alone. Roles combine by union of permitted actions, subject to resource ACLs, security gates and explicit denials. Admin is not a blanket grant to every private dataset or chat; privileged incident investigation is a separate audited operational action. Where practical, production release approval is performed by a different account from the submitter; an explicitly documented single-operator exception must remain auditable.

### P0.3 · Prove the privacy boundary

- [x] Restrict the OpenLIT dashboard and APIs to authorized administrators. Keep the telemetry stores on internal networks. [Insight setup](../insight.md#openlit)
- [ ] Deny direct untrusted access to MS-SWIFT and its job and artifact interfaces when the P2 execution boundary is added.
- [x] Preserve own-chat access through Open WebUI. Provide a narrow owner-scoped metrics endpoint only if required. Do not expose OpenLIT directly to ordinary users until organization membership, ingestion routing, storage, queries and exports have been qualified on the exact deployed edition. Accounts open and list only their own chats with and without Rauthy. OpenLIT stays limited to `admin`, and no owner-scoped metrics endpoint is currently required. [Verification record](../records/verification.md)
- [ ] Test two separate users, a researcher, an admin without IdP administration privileges, and overlapping role combinations. Cover guessed IDs, listing/search, chat history, traces/sessions, datasets, runs, downloads, aliases, direct backends, cancellation and exports; test missing, forged, expired, wrong-issuer and wrong-audience credentials and revoked roles. Verify forbidden objects are not enumerated or disclosed in errors. Progress: `tests/test_docker_login.py` covers WebUI and research API grants, private chats by ID, listing and search, refusals that do not disclose titles, grant removal and invalid tokens; unit tests cover expired, wrong-issuer and wrong-audience tokens and guessed run IDs; traces, datasets, aliases and downloads follow their owners' features.
- [x] Limit Ferry's WebUI chat traces to operational metadata and pseudonymous account IDs. Remove the global switches that exported prompts, answers or raw account IDs. [Chat traces](../insight.md#chat-traces)
- [ ] Define separate consent for learning and redact secrets and personal data before training export. Define access, retention, deletion and backup handling for chats, feedback, traces, datasets and derived adapters. Explain that removing a training example requires revocation or retraining when policy requires removal of its influence from existing weights. Progress: the author defined consent as the Rauthy groups `consent-awaiting`, `consent-given` and `consent-denied`, assigned by Rauthy administrators; only `consent-given` releases chats, and an account without exactly that group counts as denied. The login service bootstraps the groups; training export must read the current group when it exports. [Login roles](../open-webui.md#one-sign-in-through-the-login-service)

### P0.4 · Organizational groups and resource ACLs

- [ ] Prepare the ownership schema now for optional group ACLs on approved model aliases, adapters, datasets, knowledge bases, experiments and reports. Default to private owner access. Do not duplicate the three roles as groups. Progress: research runs have an owner and a reserved, unread grant table keyed by Rauthy group ID with the actions `use`, `submit`, `modify`, `share` and `release`. The other resource kinds take the same shape when they are introduced. [Account API](../research.md#account-api)
- [ ] Use Rauthy groups for company organization and collaboration, e.g. `dept-engineering`, `team-embedded`, `team-ml`, `project-avionics`. Group names and memberships are deployment-defined, not fixed Ferry roles. Prefer stable identifiers or an explicit mapping to ACL IDs; renames must not accidentally transfer privileges.
- [ ] Define actions such as read/use, submit, modify, share and release; require both an appropriate role and resource authorization. A project group never implicitly grants access to members' private chat histories, raw telemetry or feedback. Preserve private ownership even for employees sharing multiple groups.
- [ ] Qualify group-claim mapping from Rauthy and, if required, an upstream corporate IdP. If the pinned upstream app cannot represent overlapping groups faithfully, enforce the authoritative ACLs in Ferry rather than silently broadening access.
- [ ] Before enabling shared resources, implement and test group ACLs on list/read/write/export/inference and queued jobs, including overlapping membership, revocation, unauthorized sharing and backup/restore. P0/P1 can operate with private resources while group sharing is disabled; the group data model must be ready before artifact contracts stabilize.

**P0 gate:** Existing research baseline remains valid; all identity and privacy tests pass; no unprotected backend path; canonical roles and ownership contract documented. Group sharing remains disabled until its own tests pass.

## P0–P1 — Retire Langfuse and qualify OpenLIT

- [x] **OBS.1 · Inventory and preserve.** Closed by the author's decision to remove Langfuse without an archive; the inventory below records what was discarded. Account for historical experiments, items/datasets, margins and scores, prompt revisions, annotations, links, volumes, images, secrets and client configuration. Export through supported interfaces into a restricted portable archive with provenance, IDs, counts, checksums and missing measurements; also retain a cold backup. Restore using the pinned legacy stack in a disposable namespace and compare representative trace, score and run records. Keep restricted recovery instructions. Progress: the deployed default namespace holds four metadata-only chat events and no experiments, datasets, scores, prompts or annotations; the author waived archiving. [Verification record](../records/verification.md)
- [ ] **OBS.2 · Qualify offline.** Pin the OpenLIT release and verify chat/research OTLP, runner/GPU metrics, dashboards and delivery counters without network access. Exercise feedback, prompt versions, evaluation and comparison using a local judge where supported. Document exact feature gaps and authoritative local-run fallback. Verify the admin-only boundary before importing sensitive data.
- [x] **OBS.3 · Reconcile.** The CPU research gate matches OpenLIT's 18 items and margins with the local records, checks the admin-only dashboard boundary and the delivery loss in `loaf status` while OpenLIT is stopped. [Verification record](../records/verification.md) Scope: Reconcile OpenLIT's IDs, session/run/item counts, errors, per-arm outcomes and margins with local records; dual delivery to Langfuse is no longer possible. Preserve raw score, baseline, tolerance, provenance and missing reason in research show/export; send only truthful supported aggregates to OpenLIT. Confirm authorization. With OpenLIT stopped, verify chat, research records and bounded telemetry retry behavior; expose delivery loss in `loaf status`.
- [x] **OBS.4 · Ship OpenLIT by default.** Disable Langfuse in the shipped settings after the reference sweep, dual-delivery reconciliation and cold archive restore pass. Keep opt-in legacy recovery for migration.
- [x] **OBS.4 · Complete cutover.** Done 2026-12-06 without the rollback rehearsal, at the author's direction; the default deployment's Langfuse volumes and credentials are removed. [Verification record](../records/verification.md) Original scope: Rehearse rollback on the migration deployment and qualify its required workflows before removing Langfuse-specific runtime services, Compose, login client, ports/proxy, initialization and credentials, image build/patch, unused networks/volumes, native archive selection, OTLP attributes and score relay. Retire deployed credentials and volumes only with operator approval and verified archival. [Migration runbook](../insight.md)
- [x] **OBS.5 · Follow all entry points.** Update `insight.py`, `login.py`, `config.py`, `deployment.py`, `cli.py`, `transfer.py`, integration templates, Compose overlays, package/image manifests, `collector.py`, `otlp.py`, chat trace filter and both settings defaults. Test `loaf setup`, `build`, `download`, `run`, `stop`, `status`, `backup`, `restore` and reverse-proxy generation with telemetry enabled and disabled. Restore OpenLIT and research data into a fresh namespace. Every listed entry point now names only OpenLIT. The unit suite covers settings, plans, secrets, backup types and proxy generation with telemetry on and off; the research gate ran setup, download, run, stop, status and an OpenLIT and research restore into a fresh namespace, and the default deployment was rebuilt. [Verification record](../records/verification.md)
- [ ] **OBS.6 · Correlate and measure.** Link trace/session, opaque tenant, base identity/digest, backend/runner generation, adapter version/digest, train/eval/experiment IDs, dataset digest, prompt version and release ID on appropriate spans/records. Keep metric labels bounded and free of prompts/secrets. Track latency, queue, throughput, tokens, errors, GPU resources and evaluation summaries. Compare idle RAM/CPU, storage growth, startup, backup size, delivery loss and operational effort before and after the migration on a fixed workload.
- [ ] **OBS.7 · Preserve researcher visibility.** Identify features lost with Langfuse (including dataset-linked comparisons) and map them to MS-SWIFT/EvalScope or the P2 scoped comparison/report workflow. Keep run records authoritative; an unavailable dashboard must not disable verification or promotion. Do not add a second mandatory dashboard to close a minor UI gap.

**OBS gate:** Verified legacy archive restoration, telemetry reconciliation, rollback rehearsal, privacy enforcement and preservation of required experiment/evaluation workflows. If a necessary workflow has no qualified replacement, defer final removal rather than silently lose it.

[Proposal §7](llm-research.md#7-observability-consolidation-openlit-only)

## P1 — Shared-base inference and artifact ownership

### P1.1 · Offline-selectable backend

- [x] Add optional vLLM deployment using current CLI/configuration/lifecycle patterns. Keep Ollama default, including CPU, NVIDIA and the existing AMD support status. Pin CUDA-first vLLM image and local HF/safetensors checkpoint; qualify ROCm/CPU separately. Fail early for unsupported device, representation or adapter combinations. Done: `[vllm]`, `loaf download vllm` and the `vllm` service serve the digest-pinned vLLM 0.34.0 image with a commit-pinned safetensors checkpoint; `--cpu` and ROCm are refused before any change, and a checkpoint without safetensors fails its download. Adapter checks follow with the static adapters. The `vllm` archive type backs up the checkpoints, with the vLLM image in `images`. [vLLM](../launcher.md#vllm) · [Verification record](../records/verification.md)
- [x] Serve only configured static adapter pins from read-only mounts and activate changes through a controlled restart. Expose the per-batch LoRA limit, CPU adapter cache size and rank. `loaf download vllm` validates the PEFT configuration and weights against the staged base and records their SHA-256 digests. The server verifies those digests at startup. Runtime adapter updates are disabled and the signed router exposes only model listing and completions. [Static adapters](../launcher.md#stage-static-lora-adapters)
- [x] Default to one backend per recognized base in the managed Ollama and vLLM catalogue. `run` and `restart` deny duplicate selections unless an administrator opts in. Allow operators to select the vLLM device and memory share explicitly. The default denial and simultaneous GPU residency of Qwen GGUF in Ollama and Qwen safetensors in vLLM passed on one GPU. [Placement](../launcher.md#place-ollama-and-vllm) · [Verification record](../records/verification.md)
- [x] Apply the configured Ollama catalogue to the direct WebUI connection when vLLM is enabled. Verified that the former Qwen Ollama model stayed installed while WebUI lists and generation exposed only the configured Ollama model and the separate vLLM checkpoint. [Verification record](../records/verification.md)
- [ ] Qualify separate device placement on a multi-GPU host. Compose renders separate CUDA assignments, and physical dual-device operation is still unverified. Mirrored GGUF lineage currently comes from the operator's model entry.
- [x] Route only authorized vLLM aliases through the signed gateway. WebUI checks current model grants, the gateway filters listings and requires the exact granted alias on completions, and the router and backend match the active base and adapter pins at dispatch. Missing scopes, ungranted aliases and mismatched pins fail closed. Verified concurrent accounts and grant revocation. [Verification record](../records/verification.md)
- Gateway-controlled prefix-cache salting is reserved for [future functionality](../specification/todo.md#future-functionality).
- [x] Demonstrate two accounts using distinct conventional LoRAs on one base, then qualify ten registered aliases. The signed gateway denied cross-account requests. Streaming, restart, pin rollback, mixed scheduler batches, bounded CPU eviction/reload, and adapter-specific prefix reuse passed. The three-mode CUDA benchmark and the ten-account workload recorded timing, errors and memory. The ten-account fixture used the two approved adapters and eight distinct weight variants, with four concurrent requests. Arbitrary simultaneous adapter composition remains a separate llama.cpp research workflow. [Verification record](../records/verification.md)

### P1.2 · Validate and publish versioned artifacts

- [ ] Define canonical base manifests with HF revision, shard hashes, config, tokenizer, chat template and quantization lineage. Distinguish GGUF from safetensors digests; record conversion tool/version and qualification. Cache only required representations. Progress: `loaf download vllm` writes `loaf-base.json` with the pinned repository and commit, per-file sizes and SHA-256 digests, weight shards, tokenizer files, chat-template digest, quantization settings and one identity digest; every download and `vllm serve` verifies it. GGUF lineage still comes from the Ollama catalogue's `base_model`; conversion tool/version recording and cross-runtime qualification remain. [Base manifest](../launcher.md#vllm)
- [ ] Use content-addressed, versioned models, adapters, datasets and runs with owner, optional ACL and provenance. For conventional PEFT LoRA validate safetensors, base revision, target modules, tensor names/shapes/dtypes, finite values, rank/alpha, resource limits, licensing and digests before staging. Reject arbitrary paths, Python/pickle artifacts and unreviewed remote code. Reuse GGUF validation and record cross-runtime margin comparisons for converted compatible adapters.
- [ ] Mount bases/approved artifacts read-only for serving; give candidate workers only scoped inputs and output storage. Journal promotion, atomically update tenant/base active-version pointers and retain last-known-good. Prevent deletion of referenced artifacts. Verify interrupted publication and rollback. Maintain a capability registry keyed by backend/model/device/version and consult it for jobs and publishing. Distinguish conventional LoRA, other adapters, full checkpoints, prompt artifacts and memory changes; not all can share a vLLM base.
- [ ] Provide opt-in tenant-scoped personal memory/RAG for preferences and changing facts via existing paths where possible; exercise retrieval isolation and deletion. Use it as a cheaper baseline before weight adaptation.
- [ ] Back up and transfer approved models, adapters, run records, ownership/ACLs and activation metadata, with configuration and secrets under restricted access. Verify checksums, isolation, partial-restore rollback and deterministic selection offline.

**P1 gate:** Optional vLLM is operational on a qualified configuration; at least two users share one resident base with independently verified adapter routing; no ownership leakage; static activation/rollback and offline restore pass; Ollama remains unaffected.

[Proposal §5](llm-research.md#5-inference-backend-and-adapter-lifecycle) · [Transfer guide](../transfer.md)

## P2 — MS-SWIFT research MVP and controlled promotion

### P2.1 · Jobs and offline training

- [ ] Package optional, manually started MS-SWIFT with pinned dependencies, upstream Gradio UI/CLI and pinned EvalScope. Stage images, wheels, HF files, adapters, datasets, benchmark fixtures, tokenizers/templates, evaluation assets and license notices on connected preparation host. Disable downloads and external telemetry during offline operation. Verify a fresh disconnected restore and run. Keep serving-only deployments free of training dependencies.
- [ ] Extend the current controller with versioned declarative jobs: owner, typed engine/method/parameters, content digests, consent, seed, resource budget, evaluation suite and publication target. Resolve via reviewed recipes to fixed argument vectors; do not evaluate arbitrary user-supplied shell/Python in the managed path. Use a persistent serialized queue and constrained worker or trusted external launcher. Enforce time/GPU/CPU/RAM/disk limits, read-only inputs, disabled network and cancellation. Do not mount Docker socket or give launcher privilege to UI/controller.
- [ ] Persist submissions, state changes, exit status, resolved arguments, software/image versions, hardware/device, seed, dataset splits, tokenizer/template, logs, metrics, raw evaluation outcomes and output hashes. Test idempotent retries, cancellation, limits and worker/controller restart. Distinguish live `new-request` observations, replay, chat traces and training observations. Store TensorBoard-compatible logs by run ID; emit summary OTLP by default.
- [ ] Schedule training according to configured GPU availability and reserve serving resources. If simultaneous serving and training do not fit, fail admission or use an explicitly approved maintenance window; do not silently evict the resident production model. Record queue/admission and actual resource consumption.

### P2.2 · Research execution and WebUI isolation

- [ ] Review the pinned upstream WebUI and its arbitrary-command execution warning. Treat the native Gradio interface as a code-capable environment, not a safe shared multi-tenant form. Rauthy authentication is necessary but does not sandbox commands. Never expose an unrestricted shared MS-SWIFT process to the company network.
- [ ] Prefer controlled recipes executed through the managed job API for ordinary researchers. If the full native UI is offered, provide on-demand isolated workspaces per researcher (or explicitly approved collaboration trust boundary) with an authenticated access proxy; otherwise limit it to trusted operators in an isolated environment. No requirement for a permanently loaded model per workspace.
- [ ] Restrict workspace mounts to approved read-only bases, authorized datasets and scoped scratch/output; deny other tenants' paths, production credentials, active-adapter write access, host devices beyond assigned GPU, container runtime socket and unrestricted network. Use non-root workers, dropped capabilities, appropriate sandboxing and quotas. Document the isolation threat model; use stronger isolation if researchers are not mutually trusted or container boundaries are insufficient.
- [ ] Apply GPU/time/disk/CPU/RAM quotas and admission control to UI-launched work as well as controller jobs. A Gradio launch must not bypass job limits or obtain release privileges. Direct UI jobs remain experimental until imported through a scoped path with equivalent provenance, validation, evaluation and approval. Do not allow direct artifact activation from UI.
- [ ] Test workspace A/B cross-access, forged workspace IDs, role revocation, filesystem traversal/symlinks, attempts to reach host credentials/serving paths or bypass budgets, concurrent sessions and cleanup. Deny shared direct access if isolation cannot be qualified. Ensure ordinary chat survives a research workspace failure.

### P2.3 · Research recipe catalog and no-code usability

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

[Proposal §§8–9](llm-research.md#8-experiment-lifecycle-and-self-improvement)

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

[Proposal §4](llm-research.md#4-technique-prioritization-and-coverage)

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

[Proposal roadmap](llm-research.md#10-implementation-roadmap-and-merge-gates)

## Handoff for each phase

- [ ] Update README, owning CLI/configuration/Open WebUI/insight/research/launcher/models/transfer/upgrade/troubleshooting/release guides, recipes and examples. Document canonical roles, ACLs, qualified backend/model/device combinations, offline assets/licensing, archive access and deletion and operator recovery. Preserve dated verification records as historical evidence. Request approval for relevant specification edits.
- [ ] Execute documentation checks and applicable `loaf test --badges` suites in disposable non-default namespaces; clean up afterwards. Verify exact installed artifacts/release bundles on a disconnected destination and test supported optional-service combinations. Record commit, image/model digests, requirements, outcomes, skips with reasons and follow-up checks with timestamps.
- [ ] Perform independent audit under the development workflow; resolve or explicitly record findings before release. Do not mark a gate complete based on documentation or mocked success alone. Record measured resource impact and deviations from approved requirements.

[Testing](../specification/testing.md) · [Development workflow](../specification/development.md) · [Verification record](../records/verification.md)

## Reference and scope

- Upstream [MS-SWIFT WebUI documentation](https://swift.readthedocs.io/en/latest/GetStarted/Web-UI.html), [MS-SWIFT source](https://github.com/modelscope/ms-swift) and [vLLM LoRA documentation](https://docs.vllm.ai/en/latest/features/lora.html): recheck against pinned versions during qualification.
- [Rauthy](https://github.com/sebadob/rauthy), [Open WebUI](https://github.com/open-webui/open-webui), [OpenLIT](https://github.com/openlit/openlit): qualify actual claim mapping, access enforcement and available features in the selected editions.
- Revised from the [branch TODO](https://github.com/lfech/local-ai-ferry/blob/llm-research/docs/proposals/llm-research-todo.md) retrieved on 2026-12-05 and the subsequent architecture review. The [verification record](../records/verification.md) holds implementation evidence for completed checks.
