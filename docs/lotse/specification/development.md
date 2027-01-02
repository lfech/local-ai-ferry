# Development

See [Requirements](requirements.md) for the binding design, [the method](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/docs/controllable-subspaces.md) for the first
research topic, and the [development record](../records/development.md) and
[verification record](../records/verification.md) for completed work.

## Direction

The author's current direction:

+ Fast features first.
+ Tests are only basic regression tests for now.
+ Code is well spaced and commented in the spirit of the Linux kernel, but without deep indentation.

## Workflow

Skip empty steps:

1. If working on a non-main branch, ask the author whether to merge the main branch with the latest changes into the current branch. Always test this merge before continuing.
2. Resolve and carry out [Problem Fixes](#issue-fixing).
3. Implement new [Core Functionality](#core-functionality), split into work packages and dispatched by the
   [team rules](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/AGENTS.md#agent-delegation): each package with its owned files and an acceptance test written
   before it starts.
4. Always skip the [Optional Functionality](#future-functionality).
5. Test according to [Testing](#testing), by the verification line, independent of the package's developers.
6. Run the additional [Audit](#audit), by an auditor started fresh by the team lead.
7. Update record entries as necessary in the folder [Records](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/docs/records).
8. If necessary, do [Archiving](#archiving).
9. If necessary, update the [documentation](#documentation-updating).

Passive rules are found in [passive rules](#passive-rules).
Backward compatibility is prohibited before version v1.0.0. Reasoning: keeping the API / CLI slim.

### Passive Rules
General rules:
+ Always clean up after you unless explicitly exempted therefrom.
+ Everything downloaded or generated stays under `data/`, which is not committed.
+ Never overwrite recorded results; write to a new output folder.
+ Never regex-patch code.
+ Do not start a second GPU run while one is active: every GPU job runs under `flock /tmp/lotse-gpu.lock`, test
  containers under `/tmp/lotse-docker.lock`, one `cargo` build at a time ([machine resources](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/AGENTS.md#machine-resources)).

Development style rules:
+ no confusing or misleading CLI -> intuitive design and naming
+ correctness of the mathematics before speed
+ reduced complexity and simplicity while keeping full functionality
+ understandability of code before resource effectiveness - if resources are not central
+ code goes where the [role rules](https://github.com/lfech/lotse/blob/fc7f5f95a985ed4d625346855d007de4f729326d/AGENTS.md#role-rules) place it

### Experiments

+ Success thresholds are written down before a run and are not moved afterwards.
+ Solving, tuning and testing use separate contexts.
+ Baselines get the same target change and the same tuning budget.
+ Random seeds are explicit, so that a run can be repeated.
+ Negative results are reported as plainly as positive ones.
+ Hypothesis, observed result and interpretation are kept apart.

### Issue Fixing

Match the numbered [problem fix decisions](../issues/resolutions.md#problem-fix-decisions) to the [active issues](../issues/issues.md). Any missing items shall mean to carry out your proposed fix. Report any resolution that cannot be matched to an issue before changing the issue or its resolution.

### Core functionality

Implement the next development cycle's core functionality defined in [todo](todo.md#core-functionality).

### Future functionality

The not yet chosen future features are in [future functionality](todo.md#future-functionality).

### Testing

Run the tests according to [Testing](testing.md).

Record verification with timestamp, timezone, scope, outcome and skips, and keep implementation, expected behavior and observed results apart. Check changing upstream claims against the official project or publisher. The newest entry always comes first, older ones later.

### Audit

Then run further verification with the following prompt:

```txt
You are an independent auditor. Forget all you know about this repository and clean your cache.
1. Make yourself familiar with this repository.
2. Try to fill any gaps in the testing and verification that has been done.
3. Review this repository and propose resolutions for any problems arising.
```

### Archiving
Keep the `docs/records` documentation each between min. 500 and max. 1000 lines, if one grows over that, write the old entries into a file `yyyymmdd-<record_name>.md` in `docs/records/archive.tar.gz`. Keep entry boundaries intact while archiving.
Keep the entries exactly as they were during the procedure.

### Documentation Updating
Explain each behavior in one place and link to it from elsewhere: commands and options in the [CLI reference](../cli-help.md), every other topic in the file that the [documentation map](../README.md#documentation) names. Change that file and its examples together with the behavior.
