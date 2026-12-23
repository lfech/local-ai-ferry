# Local AI Ferry — Community Improvement Initiatives

This document turns the proposed community-engagement initiatives into practical work packages. The focus is on the repository's most pressing shortcomings: insufficient independent review, security assurance gaps, incomplete failure testing, maintainability risks, and Debian deployment quality.

## Prioritization

| Priority | Initiative | Main community | Primary outcome |
|---|---|---|---|
| P0 | A. OpenSSF baseline assessment | OpenSSF | Evidence-backed security and project-quality baseline |
| P0 | B. External threat modelling | OWASP | Documented threat model and testable security requirements |
| P0 | C. Backup/restore fault injection | Python community, OpenSSF | Repeatable tests for failure and recovery behaviour |
| P1 | D. Codebase maintainability review | Python community | Prioritized, evidence-based refactoring backlog |
| P1 | E. Debian installation review | Debian Mentors | Reproducible installation, upgrade, and removal procedures |

---

## Initiative A — OpenSSF Baseline assessment

**Priority:** P0  
**Suggested community:** [OpenSSF](https://openssf.org/getinvolved/)  
**Reference:** [OpenSSF Best Practices](https://www.bestpractices.dev/)

### Objective

Assess Local AI Ferry against an established open-source security and development-practice framework. Use the assessment to identify gaps and make claims only where supporting evidence exists.

### Steps

1. Read the OpenSSF Best Practices criteria and select the appropriate initial target.
2. Create a checklist mapping each applicable criterion to:
   - Current repository evidence.
   - Status: met, partially met, not met, or not applicable.
   - Missing evidence or implementation work.
   - Responsible person and follow-up issue.
3. Prioritize foundational controls:
   - Published security policy and vulnerability-reporting process.
   - Supported release and maintenance policy.
   - Dependency inventory and vulnerability monitoring.
   - Automated tests and documented test execution.
   - Review expectations for changes.
   - Release artifact integrity and provenance.
   - Maintainer continuity and project governance.
4. Open GitHub issues for unmet criteria. Keep each issue small and verifiable.
5. Ask OpenSSF participants for feedback on the assessment and interpretation of criteria.
6. Reassess after the highest-priority gaps have been addressed.

### Deliverables

- A committed, evidence-linked assessment.
- A prioritized issue backlog.
- Documented release and contribution expectations.
- A public badge only when its requirements are genuinely satisfied.

### Acceptance criteria

- Every claimed criterion has a repository link or other reproducible evidence.
- Unmet criteria are visible and tracked.
- No badge or security claim is presented as proof of a comprehensive security audit.

---

## Initiative B — External threat modelling

**Priority:** P0  
**Suggested community:** [OWASP](https://owasp.org/) and [local OWASP chapters](https://owasp.org/chapters/)

### Objective

Obtain independent feedback on the system's trust boundaries, attack surface, privilege model, and security assumptions. The result should be a threat model that leads to concrete security requirements and tests.

### Preparation

1. Prepare a concise architecture diagram showing services, Docker networks, volumes, host interfaces, credentials, and data flows.
2. Mark trust boundaries and identify which components can:
   - Access the Docker socket or Docker API.
   - Execute commands.
   - Read or write host-mounted files.
   - Access secrets.
   - Communicate with other services.
   - Reach the internet or other host networks.
3. Document intended deployment modes, including online, offline, and any claimed isolated or air-gapped configurations.
4. Clearly distinguish verified controls from assumptions.

### Review focus

Ask reviewers to examine at least these boundaries:

1. Host ↔ Docker daemon.
2. Open WebUI ↔ MCP tools.
3. Open WebUI ↔ terminal containers.
4. Research UI ↔ research runner.
5. Runner ↔ training workers.
6. User data and secrets ↔ exported archives.
7. Container networks ↔ host and external networks.

Consider threats such as:

- Privilege escalation and Docker socket exposure.
- Container breakout and unsafe bind mounts.
- Credential leakage through logs, environment variables, or archives.
- Authorization bypass and cross-user data access.
- Arbitrary command execution through tools or runners.
- Server-side request forgery and unintended network access.
- Malicious or compromised container images and dependencies.
- Unsafe archive extraction, including path traversal and symlink handling.
- False confidence caused by describing a deployment as offline or air-gapped without enforcing that property.

### Steps

1. Hold a focused threat-modelling session with external participants.
2. Record assets, actors, entry points, trust boundaries, threats, and existing mitigations.
3. Rate risks using a consistent method, such as likelihood and impact.
4. Convert material risks into explicit security requirements.
5. Create one issue per actionable mitigation or verification task.
6. Add regression tests for mitigations where practical.
7. Revisit the threat model whenever architecture or trust boundaries change.

### Deliverables

- Architecture and data-flow diagram.
- Threat model and risk register.
- Prioritized mitigation backlog.
- Security regression tests.

### Acceptance criteria

- All privileged components and trust boundaries are documented.
- High-risk threats have an owner and a mitigation or an explicitly accepted risk.
- Security claims are backed by tests or documented operational controls.
- A community discussion is not represented as a formal penetration test or security audit.

---

## Initiative C — Backup/restore fault injection

**Priority:** P0  
**Suggested community:** Python testing contributors; OpenSSF for process and assurance feedback.

### Objective

Demonstrate that backup and restore behave safely when operations fail. Successful archive creation alone is not sufficient: restoration must be tested, including interruption and recovery.

### Test scenarios

Implement automated tests for:

- Interrupted archive creation.
- Filesystem exhaustion during backup.
- Corrupted, truncated, or malformed archives.
- Malicious archive paths and path traversal.
- Symlink and hard-link handling.
- Interrupted restore.
- Existing deployment or destination conflicts.
- Invalid or inconsistent metadata.
- Concurrent backup and restore operations.
- Process termination at critical points.
- Permission errors and read-only destinations.
- Recovery after a failed operation.

### Steps

1. Identify the backup and restore state transitions and their invariants.
2. Define expected behaviour for each failure point:
   - What data must remain unchanged?
   - What temporary files must be cleaned up?
   - Can the operation be safely retried?
   - Is partial state detectable?
   - What recovery instructions are required?
3. Build tests using temporary directories and disposable Docker resources.
4. Inject failures deterministically, rather than relying only on timing-sensitive tests.
5. Verify archive contents and metadata before extraction.
6. Test extraction against traversal, symlink, and unexpected-file-type cases.
7. Test restoration into both empty and conflicting destinations.
8. Verify that failed restores do not silently damage an existing deployment.
9. Run the tests in CI where practical; mark hardware- or environment-dependent tests clearly.
10. Document the guarantees and limitations of the backup format and restore process.

### Deliverables

- Fault-injection test suite.
- Documented backup/restore invariants.
- Recovery and retry behaviour.
- CI results and reproducible test instructions.

### Acceptance criteria

- Critical failure scenarios are covered by deterministic tests.
- A failed restore cannot silently leave the target in an undocumented partial state.
- Archive extraction rejects unsafe paths and unsupported file types.
- Restore has been demonstrated on a clean environment, not merely inferred from successful backup creation.

---

## Initiative D — Codebase maintainability review

**Priority:** P1  
**Suggested community:** [Python Discord](https://pythondiscord.com/)

### Objective

Reduce the cost and risk of maintaining the Python codebase. Seek targeted reviews of critical modules rather than asking volunteers to review the entire repository.

### Suggested review targets

Start with modules that have high operational impact:

- Deployment orchestration and lifecycle management.
- Backup and restore.
- Configuration parsing and migration.
- Docker interaction and resource cleanup.
- Privilege and permission handling.
- Error handling around external processes.

### Review questions

Ask reviewers to assess:

- Whether modules have clear, cohesive responsibilities.
- Whether dependencies flow in a comprehensible direction.
- Whether circular imports or hidden coupling exist.
- Whether error handling is consistent and actionable.
- Whether types and interfaces make invalid states difficult to represent.
- Whether abstractions are justified by actual reuse or complexity reduction.
- Whether side effects are isolated sufficiently for testing.
- Whether tests verify behaviour rather than implementation details.
- Whether duplicate code or generated boilerplate can be reduced safely.

### Steps

1. Publish a short contributor guide explaining how to set up the development environment and run focused tests.
2. Select one critical module or a small group of related modules.
3. Provide reviewers with its responsibility, dependencies, and known pain points.
4. Request specific feedback rather than a general code-quality score.
5. Record findings with examples and suggested changes.
6. Separate correctness and security defects from optional style or refactoring suggestions.
7. Prioritize changes by risk reduction and maintenance benefit.
8. Refactor incrementally, keeping tests green after each change.
9. Document important architectural decisions so future contributors understand the reasoning.

### Deliverables

- Module-level review notes.
- Prioritized refactoring backlog.
- Improved module boundaries and tests.
- Updated contributor and architecture documentation where needed.

### Acceptance criteria

- At least the highest-risk modules have received review from someone other than their primary author.
- Each accepted refactoring has tests protecting existing behaviour.
- Refactoring reduces coupling or complexity without expanding feature scope.
- Review feedback and decisions are recorded in issues or pull requests.

---

## Initiative E — Debian installation review

**Priority:** P1  
**Suggested community:** [Debian Mentors](https://wiki.debian.org/DebianMentors)

### Objective

Improve the correctness and reproducibility of installation, upgrade, and removal on supported Debian systems.

### Review areas

- Filesystem hierarchy and installation paths.
- System users and groups.
- File ownership and permissions.
- Configuration and state-directory ownership.
- Systemd service lifecycle and hardening.
- Dependency declarations and version constraints.
- Upgrade and migration behaviour.
- Uninstallation and data-retention behaviour.
- Clean installation on supported Debian releases.
- Behaviour when Docker or other prerequisites are absent or misconfigured.

### Steps

1. Document the exact Debian versions and installation methods currently supported.
2. Create clean virtual-machine test environments.
3. Record every installation step and external prerequisite.
4. Ask Debian contributors to review packaging and filesystem conventions.
5. Test installation, upgrade, rollback where supported, and removal.
6. Verify that configuration and user data are neither accidentally overwritten nor deleted.
7. Test failure cases such as missing dependencies, insufficient permissions, and interrupted installation.
8. Automate repeatable checks where practical.
9. Update the installation documentation to distinguish supported configurations from experimental ones.

### Deliverables

- Debian installation and upgrade test procedure.
- Packaging and integration review findings.
- Documented data-retention and removal behaviour.
- Reproducible clean-system test results.

### Acceptance criteria

- Installation succeeds on each explicitly supported Debian version.
- Upgrade behaviour is tested with existing configuration and data.
- Removal does not unexpectedly delete user data.
- Required permissions and service behaviour are documented.
- Unsupported configurations are clearly identified.

---

## Suggested first 30 days

| Period | Work |
|---|---|
| Week 1 | Join OpenSSF; map Best Practices criteria to existing evidence; create issues for gaps. |
| Week 2 | Prepare the architecture and data-flow diagrams; request an OWASP threat-modelling discussion. |
| Week 3 | Select one critical Python subsystem; request targeted review and begin backup/restore fault-injection tests. |
| Week 4 | Ask Debian Mentors for an installation review; discuss reuse and integration choices with the LocalAI community. |

Do not attempt to run all work packages at full scale simultaneously. Start with the P0 security and recovery work, and keep the scope of each external review small enough that a volunteer can realistically contribute.

## Working principles for community engagement

1. **Ask specific questions.** A request to review one module or one trust boundary is more actionable than a request to review the whole repository.
2. **Make participation reproducible.** Provide setup instructions, test commands, architecture diagrams, and links to the relevant code.
3. **Welcome critical feedback.** The purpose is to find weaknesses, not to obtain endorsements.
4. **Do not outsource ownership.** The maintainer remains responsible for evaluating, implementing, and verifying changes.
5. **Keep evidence with the code.** Link test results, decisions, and security claims to issues, pull requests, or committed documentation.
6. **Avoid feature expansion during the initial assurance effort.** Prefer reducing risk and complexity over adding capabilities.
7. **Be transparent about AI assistance.** Explain what was generated, what has been reviewed, and what remains unverified. Do not treat generated tests as independent assurance of generated implementation.

## Definition of success

The initiatives are successful when Local AI Ferry has:

- An evidence-backed open-source security and quality baseline.
- An independently challenged threat model.
- Repeatable backup/restore failure tests and demonstrated recovery.
- External review of critical Python modules.
- Reproducible Debian installation and upgrade tests.
- A prioritized backlog that reduces complexity and security risk.
- A growing group of contributors who can review and maintain parts of the system.

The objective is not to accumulate community memberships or badges. It is to make the repository demonstrably safer, more maintainable, and less dependent on one maintainer.
