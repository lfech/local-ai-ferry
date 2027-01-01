"""Lotse's training backends, one shim each (lotse-backend.md, section 3.5.3); `lotse.backends` chooses among them.

A shim module provides, besides the plugin API of `lotse.api`:

    CAPABILITIES                     literal: "hooks" it calls, "features" it has (lotse.api.FEATURES), "arguments"
                                     it takes ("all", or the MS-SWIFT names it implements), "commands", "title",
                                     "package" (what must be installed); the same as its lotse.manifest.BACKENDS entry
    available() -> bool              whether the backend is installed in this environment
    configure(plan, argv, env)       in the launcher: the final arguments of the training (env may gain variables)
    torchrun_args() -> list          the arguments of torch.distributed.run for a multi-process training
    train(command, argv, run) -> int in the training process: the training with the hooks of `run` (None: plain)

A shim imports its backend only inside these functions, so that listing the backends imports none of them.
"""
