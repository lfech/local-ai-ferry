# Local AI Ferry — Software Quality and Assurance TODO

**Assessment baseline:** 2026-12-03  
**Scope:** LoAF deployment, provisioning, configuration, backup/restore, offline handoff, security and release engineering. AI model quality is outside scope except where model behavior is necessary to verify an infrastructure requirement.  
**Objective:** Establish exceptionally rigorous, reproducible evidence of product correctness, data preservation, recoverability and security before declaring production readiness or a stable 1.0 release.

## 1. Assessment baseline

The existing project has a strong verification foundation: unit and negative tests, Docker integration tests, CPU/GPU inference tests, installed-artifact checks, an offline release handoff procedure, regression tests and historical verification records. The review identified opportunities to strengthen structural verification, failure-mode coverage, independent assurance and operational maturity.

The review reported 461 discovered tests with one skip and a passing overall result on 2026-12-03. Selected fast-suite statement coverage reported on 2026-12-02 was 95% for `setup_command`, 87% for `cli.main`, 78% for `transfer.restore` and 76% for `transfer.backup`. These are historical, maintainer-reported observations, not independently reproduced results or repository-wide coverage. Re-establish the baseline against the current commit before using these figures for decisions.

**Priority definitions:** P0 = release blocker for the proposed high-assurance scope; P1 = required for a high-assurance 1.0 baseline; P2 = additional assurance and sustainable maintenance. Reprioritize explicitly when scope or risk changes. Unchecked items are proposed work or evidence to confirm, not assertions that the capability is absent.

## 2. P0 — Data integrity, recovery and critical failure modes

- [x] **P0-01: Define backup and restore invariants.** Specify consistency, completeness, integrity, atomicity boundaries, permitted mutations, failure semantics and recovery guarantees. Define the authoritative state after every failure phase. Include existing destination data, fresh destinations and selective restore. Done 2026-12-27: Invariants per phase: [Transfer](../loaf/transfer.md#what-a-failure-leaves).
- [ ] **P0-02: Produce a transfer failure-mode analysis.** Enumerate failure modes by operation phase, affected state, severity, detection, mitigation, recovery and verification evidence. Link all critical failure modes to tests.
- [ ] **P0-03: Implement systematic interruption and fault-injection tests.** Exercise real filesystems and Docker resources where applicable, not only mocked calls: State 2026-12-27: full disk, read-only target, I/O errors, a stopped daemon and a failing rollback are tested on real filesystems and volumes (`test_transfer_failures`), and a medium that is removed during export and import. Files are flushed to the disk before they get their final name; `test_power_loss` resets a virtual machine during an import and an export. State 2027-01-01: the power loss check cuts at every named on-disk state of the import (9 events) and the export (5 events), detected with inotify inside the machine, in a small profile by default and with 8 added time cuts per transfer and 96 MiB in the full profile (`loaf test power-loss --full`, release); a renamed state fails its timing run. ([Power loss check](../specification/testing.md#power-loss-check))
  - [ ] Abrupt power loss or equivalent hard reset during backup and restore; distinguish process termination from true storage durability testing.
  - [ ] `SIGTERM`, `SIGKILL` and restart at each critical mutation or commit boundary.
  - [ ] Disk full, inode exhaustion, read-only filesystem, permission failure and simulated I/O errors during archive creation, staging and extraction.
  - [ ] Removable storage disconnection and incomplete archive transfer.
  - [ ] Docker daemon termination, timeout and restart during image/volume operations.
  - [ ] Concurrent backup, restore, run and destructive operations; stale lock recovery.
  - [ ] Corrupted, truncated, missing, duplicated or inconsistent archive components and manifests.
  - [ ] Corrupted application databases and inconsistent live database snapshots.
  - [ ] Unsupported schema, upstream version or architecture; interrupted migrations.
  - [ ] Failed cleanup and rollback, including a second failure during recovery.
- [ ] **P0-04: Verify preservation and restart behavior.** Demonstrate that failed operations do not silently overwrite valid backups or irreplaceable destination data; incomplete archives are never advertised as valid; recovery is deterministic or produces a clearly documented manual recovery path. Verify data using content hashes, database-level checks and application-level reads, not only exit codes.
- [ ] **P0-05: Validate backup consistency with live workloads.** Establish quiescence, application-aware snapshot or equivalent consistency mechanisms and test active writes during backup. Document which transient state is deliberately excluded.
- [ ] **P0-06: Verify archive security and trust.** Test path traversal, absolute paths, symlink/hardlink escapes, special files, resource-exhaustion archives, unexpected metadata, permissions, ownership and tampered manifests. Separate accidental-corruption detection from authenticity: SHA-256 alone is not protection against an attacker able to replace both payload and manifest. Define a trusted verification mechanism where authenticity is required.
- [ ] **P0-07: Independently verify disaster recovery.** Restore a release artifact and a realistic backup on a clean, disconnected destination without access to the source system or online registries. Verify saved accounts, conversations, selected model weights, workspaces, configuration and inference according to the declared backup scope. Record commit, artifact digests, environment, commands, results and exclusions.

**Acceptance gate:** All identified critical transfer failure modes have reproducible passing tests or formally documented, risk-accepted limitations; no unresolved critical data-loss defect; recovery procedures validated against the declared operational envelope.

## 3. P0 — Security and isolation assurance

- [x] **P0-08: Establish a threat model.** Define assets, adversaries, trust boundaries, privileges and attack surfaces: host installation, Docker socket/daemon, terminal workspaces, MCP tools, WebUI accounts, API credentials, backup archives, dependencies and external networking. Done 2026-12-27: [Threat model](../loaf/threat-model.md).
- [ ] **P0-09: Verify privilege boundaries.** Test unauthorized host access, privilege escalation, container escape exposure, access to the Docker socket, unsafe mounts and cross-deployment interference. Document which guarantees are delegated to Docker, the host and upstream components.
- [ ] **P0-10: Verify cross-account isolation.** Test workspace ownership, file and credential access, API authorization, terminal sessions, shared tools and persistent storage with multiple distinct accounts. Include negative authorization cases.
- [ ] **P0-11: Establish the offline security contract.** Clearly distinguish offline functionality from network isolation. Verify absence of unauthorized egress in an externally enforced isolated test environment; exercise DNS, HTTP(S), tools, model pulls, telemetry and other relevant network paths. Document host firewall/network requirements rather than treating an application flag as an air-gap guarantee. State 2026-12-27: the contract is in the [threat model](../loaf/threat-model.md#what-offline-means); the test in an externally isolated environment is open.
- [ ] **P0-12: Protect backup secrets.** Inventory credentials and sensitive data in archives and logs; specify permissions, encryption-at-rest guidance or support, key handling, safe storage and restoration behavior. Test secret leakage and redaction.
- [ ] **P0-13: Obtain independent security review.** Arrange review by a qualified reviewer independent of the implementation, including targeted penetration testing where appropriate. Track findings, remediation, retest evidence and residual risk. Do not equate automated scanning with penetration testing.

**Acceptance gate:** No unresolved critical security findings; high-risk findings resolved or explicitly accepted for a narrowly defined use case. Security claims are limited to verified boundaries and environments.

## 4. P0 — Requirements and verification traceability

- [ ] **P0-14: Baseline critical software requirements.** Assign stable identifiers to data preservation, integrity, backup completeness, restore consistency, account isolation, offline functionality, error handling and destructive-operation safeguards. Make each requirement testable and unambiguous.
- [ ] **P0-15: Establish bidirectional traceability.** Link requirements to design, implementation, verification cases and evidence. Link each critical test back to its requirement or identified failure mode. Keep the matrix version-controlled and check it in CI where feasible.
- [ ] **P0-16: Define anomaly and release disposition procedures.** Record defects, severity, affected requirements, reproduction, root cause, corrective change, regression evidence and closure. Require explicit approval and rationale for waivers and skipped critical tests.
- [ ] **P0-17: Make critical operational limits explicit.** Specify supported platforms, installation prerequisites, versions, archive formats, resources, privileges, recovery guarantees and exclusions. Reject unsupported conditions safely where practical.

Example trace (illustrative identifiers, not existing project IDs):

```text
REQ-TRF-014: Reject corrupted archives before modifying existing persistent data.
  -> DES-TRF-008: Pre-mutation validation and staged restoration
  -> Implementation: transfer.py (relevant functions)
  -> TST-TRF-042: Corrupted archive with pre-existing destination data
  -> Evidence: commit SHA, artifact digest, environment, test result, logs
```

**Acceptance gate:** 100% of baselined critical requirements have linked verification cases, objective evidence and a recorded disposition. No critical requirement remains unverified without a formally approved limitation that precludes unsupported release claims.

## 5. P1 — Structural verification and test effectiveness

- [ ] **P1-01: Establish repository-wide coverage.** Measure statement and branch coverage against a pinned commit. Report unit, integration and combined coverage separately, collecting subprocess coverage where appropriate. Define and justify exclusions; distinguish executed code from asserted behavior.
- [ ] **P1-02: Close critical transfer coverage gaps.** Prioritize `transfer.backup`, `transfer.restore`, archive validation, configuration merging, operation locking, credential handling and destructive operations. Exercise error handling and cleanup branches.
- [ ] **P1-03: Enforce coverage in CI.** Add explicit thresholds and per-critical-module checks; prohibit silent regression. Require evidence-based review of exclusions, infeasible branches and threshold changes.
- [ ] **P1-04: Add mutation testing.** Begin with transfer validation, restore decisions, configuration merging and critical authorization logic. Triage surviving mutants; improve tests or document equivalent mutants. Record tool, configuration, denominator and score.
- [ ] **P1-05: Add property-based and fuzz testing.** Focus on configuration parsing/merging, archive paths and manifests, serialization, version compatibility and CLI input boundaries. Preserve failing seeds and minimize reproducible cases.
- [ ] **P1-06: Review test quality.** Identify weak assertions, over-mocking, tests coupled to implementation details, nondeterminism, duplicate cases and silent prerequisite skips. Require explicit assertions of unchanged state on rejected operations.
- [ ] **P1-07: Maintain defect-oriented regression tests.** For each critical fix, demonstrate the test fails against the defective implementation and passes after the correction, with adjacent behavior checked. Preserve the reproduction and evidence.

### Proposed quantitative acceptance targets

| Metric | Proposed target |
|---|---:|
| Repository-wide statement coverage | ≥ 95% |
| Critical transfer statement coverage | 100% where feasible |
| Critical transfer branch coverage | ≥ 95%; target 100% feasible branches |
| Identified critical failure modes verified | 100% |
| Critical requirements traced to tests and evidence | 100% |
| Critical logic mutation score | ≥ 90% of valid, non-equivalent mutants |

These are project-specific proposals, not certification requirements. Define the denominator and scope for every metric. Coverage and mutation scores supplement behavioral verification; neither proves correctness. Do not add low-value tests merely to reach a percentage.

## 6. P1 — System, integration and offline acceptance testing

- [ ] **P1-08: Expand offline release handoff coverage.** Preserve the existing preparation → backup → read-only transfer → isolated destination → setup → restore → authenticated use workflow. Test all supported optional services and risk-relevant combinations, not just the minimal configuration.
- [ ] **P1-09: Establish a platform and configuration matrix.** Cover declared Debian versions, Python versions, wheel/standalone/Debian installations, CPU/NVIDIA and other explicitly supported accelerators and architectures. Label experimental configurations separately. Use risk-based pairwise combinations plus mandatory critical paths; document unsupported combinations.
- [ ] **P1-10: Verify transfer compatibility across releases.** Test current and supported older backup versions, supported upgrade/migration paths, explicit rejection of incompatible versions, and rollback where supported. Include selective backup/restore and model-store merging.
- [ ] **P1-11: Verify upstream service contracts.** Test supported Open WebUI, Ollama, Open Terminal, MCPO and other selected dependency interfaces. Validate settings and schema compatibility; avoid undocumented internal dependencies where feasible. Detect upstream changes before release.
- [ ] **P1-12: Test authentic offline bootstrapping.** Start with clean package caches, Docker images, volumes and model stores in an isolated environment. Verify installation artifacts and all required dependencies are present and that absent prerequisites cause actionable errors. Test the actual released files rather than only source checkouts.
- [ ] **P1-13: Test lifecycle and idempotence.** Exercise repeated setup, start, stop, update, backup, restore and uninstall where supported; verify interrupted setup can be resumed or repaired and unrelated deployments remain unchanged. State 2026-12-27: the Debian package's upgrade, interrupted configuration, removal and reinstall are tested on Debian 12 and 13.
- [ ] **P1-14: Automate representative IDE integration verification.** Validate generated Continue/VS Code configuration, API authentication, model selection, TLS/network assumptions and offline behavior within the declared supported scope.

**Acceptance gate:** The supported compatibility matrix is documented and critical paths pass on release artifacts. Known unsupported or untested combinations are explicitly identified; unavailable prerequisites are not counted as passes.

## 7. P1 — CI, supply chain and release engineering

- [ ] **P1-15: Define mandatory CI gates.** Require baseline tests, static checks, coverage, dependency auditing and applicable integration tests before merge/release. Run expensive full-system verification on a scheduled cadence and before release. Distinguish skipped, failed, errored and passed jobs.
- [ ] **P1-16: Establish reproducible builds.** Pin toolchains, dependency versions and container image digests where feasible. Build identical release inputs independently and compare outputs; document unavoidable nondeterminism and platform-specific artifacts.
- [ ] **P1-17: Produce dependency inventories and SBOMs.** Include Python packages, OS packages, container images and bundled components. Record version, source, digest and applicable license; include upstream components within the declared distribution scope. State 2026-12-27: `loaf-sbom.cdx.json` of each release covers the locked packages, upstream images and runtime; OS packages inside images and licenses are open.
- [ ] **P1-18: Verify release authenticity and provenance.** Build on existing signed commits and attestations; verify artifact signatures/attestations and trust roots during download and offline handoff. Document key rotation and compromise handling.
- [x] **P1-19: Automate vulnerability monitoring.** Scan dependencies, images and bundled packages; define severity thresholds, exception expiry and response workflow. Document how disconnected installations receive security updates. Done 2026-12-27: Dependabot and the workflow `vulnerability-scan.yml`; severity and offline updates in [Releases](../loaf/releases.md#inventory-and-vulnerabilities).
- [ ] **P1-20: Establish release evidence packages.** Archive commit SHA, configuration, test environment, exact artifact hashes, test results, coverage, known anomalies, SBOM, provenance and release approval. Provide a clear mapping from released artifacts to verification evidence.
- [ ] **P1-21: Require independent release review where feasible.** Separate implementation and approval for critical changes; record review findings and closure. If staffing prevents independence, document the limitation rather than implying it exists.

## 8. P2 — Architecture, maintainability and operational maturity

- [ ] **P2-01: Continue the complexity audit.** Identify oversized orchestration functions, coupling, deep control flow and implicit state transitions. Define complexity budgets for critical code and prioritize risk-based decomposition. State 2026-12-27: `run_command`, `setup_command`, `export_command`, `backup` and `restore` are split, and so are Luntu's `make_app` and `plan`: no function of its backend is longer than 100 lines.
- [ ] **P2-02: Introduce explicit contracts and state machines where beneficial.** Separate transfer planning, validation, staging, mutation/commit and cleanup. Document failure semantics and transaction boundaries. Preserve external behavior during refactoring through characterization and regression tests. State 2026-12-27: transfer planning, staging, publishing and rollback are separate functions; no state machine yet.
- [ ] **P2-03: Strengthen static analysis.** Add linting, type checking, complexity metrics and security-oriented static analysis; establish justified exception handling and CI enforcement. Prioritize critical modules. State 2026-12-27: in CI, Ruff checks the whole package and mypy every module of the launcher; all of them with `strict_optional`, and a second mypy run checks the programs under `data/docker`.
- [ ] **P2-04: Verify scale and resource bounds.** Exercise realistic multi-gigabyte and, where supported, terabyte-scale archives, many files, large databases and multiple models. Measure peak memory, temporary disk usage, elapsed time and I/O; define acceptable bounds and preflight checks.
- [ ] **P2-05: Conduct endurance and repeated recovery tests.** Run repeated backup/restore/update cycles and long-duration workloads; detect leaks, orphaned containers/volumes, stale locks, storage growth and degraded responsiveness.
- [ ] **P2-06: Independently reproduce on physical hosts.** Validate clean offline installation and recovery on multiple independent machines, including different supported hardware configurations. Do not treat containerized destinations as complete substitutes for physical-host verification.
- [ ] **P2-07: Improve diagnostics and operator recovery.** Provide actionable errors, preflight checks, structured or machine-readable diagnostics where useful, and safe recovery documentation. Verify logs do not expose secrets.
- [ ] **P2-08: Maintain documentation as a verified artifact.** Continue automated link, command reference and shell syntax checks. Add executable examples and versioned operator runbooks. Test documentation against actual release artifacts where practical.
- [ ] **P2-09: Establish operational feedback.** Track defects, supported-platform reports, recovery outcomes and recurring failures. Use observed field data to refine the test matrix and operational risk assessment without claiming reliability statistics unsupported by sample size.

## 9. Definition of done for the proposed high-assurance 1.0 scope

- [ ] All P0 and P1 items are completed or have explicit, narrowly scoped, reviewed dispositions; no waiver permits an unsupported critical safety, security or data-preservation claim.
- [ ] Critical requirements, failure modes, tests and evidence are fully traceable.
- [ ] Critical backup/restore interruption tests demonstrate the declared recovery guarantees and preservation invariants.
- [ ] Supported release artifacts pass clean offline handoff verification, including the supported compatibility scope.
- [ ] Structural coverage and mutation targets are met or deviations are objectively justified and reviewed.
- [ ] No unresolved critical defects; high-risk defects and security findings have explicit dispositions consistent with release scope.
- [ ] Independent verification and security review evidence is available, or any lack of independence is explicitly disclosed and assurance claims are reduced accordingly.
- [ ] Reproducible release inputs, artifact integrity/provenance, dependency inventory and verification records are retained.
- [ ] Operational limits, excluded backup state, recovery procedures, security boundaries and unsupported configurations are documented.
- [ ] Release approval references the exact tested commit and artifact digests; known anomalies and residual risks are published.

## 10. Review references and limitations

- [LoAF repository](https://github.com/lfech/local-ai-ferry)
- [Testing record](testing.md)
- [Verification record](verification.md)
- [Verification specification](../specification/testing.md)
- [Transfer documentation](../loaf/transfer.md)
- [Transfer implementation](../../python-package/src/loaf/transfer.py)
- [Transfer tests](../../python-package/tests/test_transfer.py)
- [Release handoff test](../../python-package/tests/release_handoff.py)

This backlog translates the preceding repository-based review into proposed work and acceptance criteria. The review did not independently execute the test suite, audit the complete source tree, measure coverage or perform penetration testing. Repository links point to the moving `main` branch; pin evidence to exact commits when completing the tasks. Reconcile this backlog with existing implementation and verification records before assigning work, so verified capabilities are credited rather than unnecessarily reimplemented.

The goal is high assurance appropriate to infrastructure software, not a claim of aerospace, safety-critical or other formal certification. Prioritize evidence of non-destructive failure and recoverability over feature expansion or raw test counts.
