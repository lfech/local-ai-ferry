"""One training process: the backend's training with the hooks of the run's modules.

`lotse train` calls `main` in its own process for one GPU; under torchrun every rank runs `python -m lotse.worker`.
The backend is the plan's (LOTSE_RUN), MS-SWIFT without a plan.
"""

import sys

from . import backends
from .runtime import Run


def main(argv: list[str]) -> int:
    command, arguments = argv[0], argv[1:]
    run = Run.from_environment()
    backend = run.plan.get("backend", backends.DEFAULT) if run is not None else backends.DEFAULT
    return backends.shim(backend).train(command, arguments, run)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
