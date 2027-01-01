"""The swift shim: MS-SWIFT 4.6 calls Lotse's hooks through the name `lotse` in its three maps.

MS-SWIFT looks the names up when it builds the trainer (`--optimizer`, `--callbacks`, `--loss_type`). `install` adds
them to the maps of the running process, so no `external_plugins` file is needed and nothing is patched: the maps are
MS-SWIFT's documented extension points ("Add your own optimizers here"). The optimizer wraps the one that the run
would have used otherwise (LOTSE_BASE_OPTIMIZER, default AdamW). The calls themselves are in `lotse.api`.
"""

import importlib.util
import os

from .. import api, arguments

NAME = "lotse"
BASE_ENV = "LOTSE_BASE_OPTIMIZER"
PIPELINES = {"pt": "pretrain_main", "sft": "sft_main", "rlhf": "rlhf_main"}
CAPABILITIES = {
    "title": "MS-SWIFT", "package": "swift", "commands": ["pt", "sft", "rlhf"], "arguments": "all",
    "hooks": ["pre", "optimizer", "callback", "loss", "post"],
    "features": ["autograd_loss", "token_weights", "optimizer_regroup", "model_forward", "full", "qlora", "rlhf",
                 "multi_gpu"],
}


def available() -> bool:
    return importlib.util.find_spec(CAPABILITIES["package"]) is not None


def configure(plan: dict, argv: list, environment: dict) -> list:
    """The run's arguments with the names `lotse` where its modules have hooks; the base optimizer goes to
    BASE_ENV."""
    from ..config import ConfigError
    use, given = api.uses(plan), arguments.parse(argv)
    if use["optimizer"]:
        base = given.get("optimizer")
        if base and base != NAME:
            environment[BASE_ENV] = base
        argv = arguments.set_arg(argv, "optimizer", NAME)
    if use["callback"]:
        callbacks = [c for c in arguments.as_list(given.get("callbacks")) if c != NAME] + [NAME]
        argv = arguments.set_arg(argv, "callbacks", callbacks)
    if use["loss"]:
        if given.get("loss_type") not in (None, NAME):
            raise ConfigError([f"the run sets loss_type {given['loss_type']}, which a Lotse loss module would "
                               f"replace; choose one"])
        argv = arguments.set_arg(argv, "loss_type", NAME)
    return argv


def torchrun_args() -> list:
    from swift.cli.main import get_torchrun_args
    return get_torchrun_args()


def train(command: str, argv: list, run) -> int:
    """MS-SWIFT's pipeline in this process, with Lotse's names installed when there is a run."""
    from swift.cli.utils import try_use_single_device_mode
    try_use_single_device_mode()
    if run is not None:
        install(run)
    import swift.pipelines
    getattr(swift.pipelines, PIPELINES[command])(argv)
    return 0


def sink(trainer):
    """The metric sink of MS-SWIFT: its trainer's averaged custom metrics of the training log."""
    return lambda name, value: trainer.custom_metrics["train"][name].update(value)


def install(run):
    """Register the `lotse` optimizer, callback and loss for this process."""
    from swift.callbacks import TrainerCallback, callbacks_map
    from swift.loss import BaseLoss, loss_map
    from swift.optimizers import OptimizerCallback, optimizers_map

    lotse = api.Dispatcher(run, "swift")

    def attach(trainer):
        if trainer is not None:
            lotse.attach(trainer, sink(trainer))

    class LotseOptimizer(OptimizerCallback):
        def __init__(self, args, trainer):
            super().__init__(args, trainer)
            base = os.environ.get(BASE_ENV) or "default"
            if base == NAME:
                raise RuntimeError("the base optimizer of Lotse cannot be Lotse")
            self.base = optimizers_map[base](args, trainer)
            attach(trainer)

        def create_optimizer(self, model=None):
            optimizer = self.base.create_optimizer(model=model)
            return lotse.wrap_optimizer(optimizer, model if model is not None else self.trainer.model)

        def create_scheduler(self, num_training_steps, optimizer):
            return self.base.create_scheduler(num_training_steps, optimizer)

    class LotseCallback(api.LotseCallback, TrainerCallback):
        def __init__(self, args, trainer):
            super().__init__(args, trainer)
            self.lotse = lotse
            attach(trainer)

    class LotseLoss(BaseLoss):
        def __init__(self, args, trainer):
            super().__init__(args, trainer)
            attach(trainer)
            lotse.loss_owner()  # exactly one loss module, checked before the first step

        def __call__(self, outputs, labels, *, num_items_in_batch=None, loss_scale=None, **kwargs):
            if self.trainer is not None and self.trainer.template.sequence_parallel_size > 1:
                raise RuntimeError("the Lotse loss does not support sequence parallelism")
            return lotse.loss(outputs, labels, num_items_in_batch, loss_scale)

    optimizers_map[NAME] = LotseOptimizer
    callbacks_map[NAME] = LotseCallback
    loss_map[NAME] = LotseLoss
