# Development

See [Requirements](requirements.md) for the binding design, [Architecture](../loaf/architecture.md) for implemented workflows and deployment
design, and the [development record](../records/development.md) and
[verification record](../records/verification.md) for completed work.

## Workflow

Skip empty steps:

1. If working on a non-main branch, ask the author whether to merge the main branch with the latest changes into the current branch. Always test this merges before continuing.
2. Resolve and carry out [Problem Fixes](#issue-fixing).
3. Implement new [Core Functionality](#core-functionality), split into work packages and dispatched by the
   [team rules](../../AGENTS.md#agent-delegation): each package with its owned files, its namespace and an acceptance
   test written before it starts.
4. Always skip the [Optional Functionality](#future-functionality).
5. Execute and record a few items in traceability according to [Assessment](../records/quality-assurance.md).
6. Test according to [Testing](#testing), by the verification line, independent of the package's developers.
7. Run the [vulnerability check](#vulnerability-check) whenever pins, lock files or images changed, and before every release.
8. Run the additional [Audit](#audit), by an auditor started fresh by the team lead.
9. Update record entries as necessary in the folder [Records](../records/).
10. If necessary, do [Archiving](#archiving).
11. If necessary, update the [documentation](#documentation-updating).

Passive rules are found in [passive rules](#passive-rules).
Backward compatibility is prohibited before version v1.0.0. Reasoning: keeping the API / CLI slim.

Test badges with `loaf test --badges` record suite results in `docs/records/testing.md`.
Record verification scope, findings and follow-up checks go to `docs/records/verification.md`.

### Passive Rules
General rules:
+ Always clean up after you unless explicitly exempted therefrom.
+ Settings can be patched in docker images and database values set. But never patch code by regex-matching.
+ Any patching of upstream images requires explicit author approval. Settings in the environment do not.
+ Never use the default loaf namespace for testing.
+ Clean up exited containers, dangling images and build context, unused volumes and networks.
+ No dependencies on version-changeable behavior in upstream images.

Development style rules:
+ no confusing or misleading CLI -> intuitive design and naming
+ correctness and safety of code regarding sensitive offline environments
+ reduced complexity and simplicity while keeping full functionality
+ understandability of code before resource effectiveness - if resources are not central

### Issue Fixing

Match the numbered [problem fix decisions](../issues/resolutions.md#problem-fix-decisions) to the [active issues](../issues/issues.md). Any missing items shall mean to carry out your proposed fix. Report any resolution that cannot be matched to an issue before changing the issue or its resolution.

### Core functionality

Implement the next development cycle's core functionality defined in [todo](todo.md#core-functionality).

### Future functionality

The not-yet choosen to be implemented future todos defined in [future functionality](todo.md#future-functionality)

### Testing

Run the tests according to [Testing](testing.md).

Record verification and testing with timestamp, timezone, scope, outcome and skips, and keep implementation, expected behavior and observed results apart. Check changing upstream claims against the official project or publisher. The newest entry always comes first, older ones later.

### Vulnerability Check

1. Pin every upstream image to its latest official release: `python3 scripts/upstream-versions.py` names each pin that
   is behind and the pin that replaces it (PKG-6). Official means a stable release tag, never a development, alpha,
   beta, release-candidate, preview or nightly tag; a moving tag such as `13-slim` is pinned at the digest it names
   now. Replace every occurrence of the old tag and digest (Dockerfiles, `config.py`, `luntu.ini`, `compose.yml`,
   tests, fixtures and guides; never the records), then follow what the new release changes: re-lock the packages
   whose Python or platform it changes, update the versions named in [dependencies](../issues/dependencies.md),
   `THIRD_PARTY_NOTICES.txt` and the guides, rebuild the images and run the test parts that use them.
   - When a newer release cannot be used yet, because a pinned dependency does not support it (vLLM 0.36.0 requires
     Python below 3.15, so the MS-SWIFT worker stays on `python:3.14-slim-trixie`), ask the author for a **hold**.
     An approved hold goes into `scripts/upstream-holds.json` with the pinned `image` (`repository:tag`), the
     `reason` and the approval. The pin must still be the latest release and digest of its line; the check prints
     it as `held` with the newest release beyond it. Remove the hold as soon as the dependency supports the newer
     line.
2. Run `python3 scripts/vulnerability-scan.py` with network access (PKG-7). It fails on every finding that a version
   update or a setting fixes, whatever its severity: update the lock file, the pin or the setting and run it again.
   An image that is behind its latest official release fails as well.
3. A finding that only a custom patch could fix is a warning, and so is a fixed package inside an image that already
   is its latest release: it needs upstream's next release or a patch. Ask the author whether to patch it.
4. When nothing is left but warnings, write the critical ones into the [security record](../records/security.md):
   timestamp and timezone, the image or lock file, the vulnerability, the package and why no update fixes it. High,
   medium and low findings stay out of it.
5. Push. On GitHub only *Upstream versions* checks the images, and it is green when every pin is current or held.

### Audit

Then run further verification with the following prompt:

```txt
You are an independent auditor. Forget all you know about this repository and clean your cache.
2. Make yourself familiar with this repository.
3. Try to fill any gaps in the testing and verification that has been done.
4. Review this repository and propose resolutions for any problems arising.
```

### Archiving
Keep the `/records` documentation each between min. 500 and max. 1000 lines, if one grows over that, write the old entries into a file `yyyymmdd-<record_name>.md` in `/records/archive.tar.gz`. Keep entry boundaries intact while archiving.
Keep the entries exactly as they were during the procedure.

### Documentation Updating
Explain each behavior in one place and link to it from elsewhere: commands and options in [CLI reference](../loaf/cli-help.md), every other topic in the guide that the repository map names. Change that guide and its examples together with the behavior.

Update stats in the README.md below the badges. Use this format:
Stats: ~89k lines of code — 74k Python (40k source, 34k tests) · 11k web · 2k shell · 2k config — and 17k lines of docs
