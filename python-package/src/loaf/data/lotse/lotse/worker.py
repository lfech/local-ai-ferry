"""One training process: install Lotse's optimizer, callback and loss, then run MS-SWIFT's pipeline.

`lotse train` calls `main` in its own process for one GPU; under torchrun every rank runs `python -m lotse.worker`.
"""

import sys

from .runtime import Run
from .swift_bridge import install

PIPELINES = {"pt": "pretrain_main", "sft": "sft_main", "rlhf": "rlhf_main"}


def main(argv: list[str]) -> int:
    command, arguments = argv[0], argv[1:]
    from swift.cli.utils import try_use_single_device_mode
    try_use_single_device_mode()
    run = Run.from_environment()
    if run is not None:
        install(run)
    import swift.pipelines
    getattr(swift.pipelines, PIPELINES[command])(arguments)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
