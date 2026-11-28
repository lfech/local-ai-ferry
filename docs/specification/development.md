# Development

See [Architecture](architecture.md) for implemented workflows and deployment
design, and the [development record](../records/development.md) and
[verification record](../records/verification.md) for completed work.

## Workflow

1. Resolve and carry out [problem fixes](#problem-fixes).
2. Implement new [core functionality](#core-functionality). 
3. Test according to [testing](#testing)
4. Run the additional [audit](#audit)

### Problem Fixes

Match the numbered [problem fix decisions](../issues/resolutions.md#problem-fix-decisions) to the [active issues](../issues/problems.md). Any missing items shall mean to carry out your proposed fix. Skip empty steps and report any resolution that cannot be matched to an issue before changing the issue or its resolution.

### Core functionality

Implement the next development cycle's core functionality defined in [todo](todo.md).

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