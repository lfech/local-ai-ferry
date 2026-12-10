# Development

See [Architecture](architecture.md) for implemented workflows and deployment
design, and the [development record](../records/development.md) and
[verification record](../records/verification.md) for completed work.

## Workflow

See the [development rules](#development-rules). Skip empty steps:

1. If working on a non-main branch, ask the author whether to merge the main branch with the latest changes into the current branch. Always test this merges before continuing.
2. Resolve and carry out [Problem Fixes](#issue-fixing).
3. Implement new [Core Functionality](#core-functionality).
4. Always skip the [Optional Functionality](#future-functionality).
4. Execute and record a few items in traceability according to [Assessment](quality-assurance.md).
5. Test according to [Testing](#testing).
6. Run the additional [Audit](#audit).
7. Update record entries as necessary in the folder [Records](../records/).
8. If necessary, do [Archiving](#archiving).

Passive rules are found in [passive rules](#passive-rules).
Backward compatibility is prohibited before version v1.0.0. Reasoning: keeping the API / CLI slim.

### Passive Rules
Always clean up after you unless explicitly exempted therefrom:
+ Settings can be patched in docker images and database values set. But never patch code by regex-matching.
+ Any patching of upstram images requires explicit author approval. Settings in the environment do not.
+ Never use the default loaf namespace for testing.
+ Clean up exited containers, dangling images and build context, unused volumes and networks.
+ No dependencies on version-changeble behavior in upstream images.

### Issue Fixing

Match the numbered [problem fix decisions](../issues/resolutions.md#problem-fix-decisions) to the [active issues](../issues/issues.md). Any missing items shall mean to carry out your proposed fix. Report any resolution that cannot be matched to an issue before changing the issue or its resolution.

### Core functionality

Implement the next development cycle's core functionality defined in [todo](todo.md#core-functionality).

### Future functionality

The not-yet choosen to be implemented future todos defined in [future functionality](todo.md#future-functionality)

### Testing

Run the tests according to [Testing](testing.md).

### Audit

Then run further verification with the following prompt:

```txt
You are an independent auditor. Forget all you know about this repository and clean your cache.
1. Make yourself familiar with this repository.
2. Try to fill any gaps in the testing and verification that has been done.
3. Review this repository and propose resolutions for any problems arising.
```

## Archiving
Keep the `/records` documentation each between min. 500 and max. 1000 lines, if one grows over that, write the old entries into a file `yyyymmdd-<record_name>.md` in `/records/archive.tar.gz`. Keep entry boundaries intact while archiving.
Keep the entries exactly as they were during the procedure.

## Development Rules
- Only read big source files like `python-package/src/loaf/cli.py` whole when absolutely necessary.
  Search them with Grep or `grep -n`, or read only the lines you need with an offset and limit.
- Explain each behavior in one place and link to it from elsewhere: commands and options in
  [CLI reference](../cli-help.md), every other topic in the guide that the repository map names.
  Change that guide and its examples together with the behavior.
- Record verification with timestamp, timezone, scope, outcome and skips, and keep implementation,
  expected behavior and observed results apart. Check changing upstream claims against the
  official project or publisher.
- Run the documentation checks from `python-package/` with
  `../.venv/bin/python -m unittest tests.test_documentation`; the verification guide lists the
  other suites. Respect session instructions about running Docker or interfering with active builds.
