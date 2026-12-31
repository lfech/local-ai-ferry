"""The bridge into MS-SWIFT 4.6: Lotse's optimizer, callback and loss under the names `lotse` in MS-SWIFT's maps.

MS-SWIFT looks these names up when it builds the trainer (`--optimizer`, `--callbacks`, `--loss_type`). `install`
adds them to the maps of the running process, so no `external_plugins` file is needed and nothing is patched: the maps
are MS-SWIFT's documented extension points ("Add your own optimizers here").

The optimizer wraps the one that the run would have used otherwise (LOTSE_BASE_OPTIMIZER, default AdamW): modules
may regroup its parameters and act before and after each step, nothing else.
"""

import os
import types

from .runtime import Run, unwrap

NAME = "lotse"
BASE_ENV = "LOTSE_BASE_OPTIMIZER"


def install(run: Run):
    """Register the `lotse` optimizer, callback and loss for this process."""
    from swift.callbacks import TrainerCallback, callbacks_map
    from swift.loss import BaseLoss, loss_map
    from swift.optimizers import OptimizerCallback, optimizers_map

    class LotseOptimizer(OptimizerCallback):
        def __init__(self, args, trainer):
            super().__init__(args, trainer)
            base = os.environ.get(BASE_ENV) or "default"
            if base == NAME:
                raise RuntimeError("the base optimizer of Lotse cannot be Lotse")
            self.base = optimizers_map[base](args, trainer)
            run.trainer = trainer

        def create_optimizer(self, model=None):
            optimizer = self.base.create_optimizer(model=model)
            model = model if model is not None else self.trainer.model
            for module in run.hooks("setup_optimizer"):
                module.setup_optimizer(model, optimizer)
            before, after = run.hooks("before_step"), run.hooks("after_step")
            if before or after:
                step = optimizer.step

                def lotse_step(_optimizer, *args, **kwargs):
                    for module in before:
                        module.before_step()
                    result = step(*args, **kwargs)
                    for module in after:
                        module.after_step()
                    return result

                # A bound method, as torch's LR schedulers expect when they wrap `step`.
                optimizer.step = types.MethodType(lotse_step, optimizer)
            return optimizer

        def create_scheduler(self, num_training_steps, optimizer):
            return self.base.create_scheduler(num_training_steps, optimizer)

    class LotseCallback(TrainerCallback):
        def __init__(self, args, trainer):
            super().__init__(args, trainer)
            run.trainer = trainer

        def on_train_begin(self, args, state, control, model=None, **kwargs):
            for module in run.hooks("on_train_begin"):
                module.on_train_begin(self.trainer, model or self.trainer.model)

        def on_step_end(self, args, state, control, model=None, **kwargs):
            for module in run.hooks("on_step_end"):
                module.on_step_end(self.trainer, model or self.trainer.model, state)
            if run.stop_reason and not control.should_training_stop:
                control.should_training_stop = True
                control.should_save = True
                control.should_log = True
            # MS-SWIFT's default flow callback ran first and decided whether this step logs.
            if control.should_log:
                run.flush_metrics()

        def on_train_end(self, args, state, control, model=None, **kwargs):
            for module in run.hooks("on_train_end"):
                module.on_train_end(self.trainer, unwrap(model or self.trainer.model), state)
            run.flush_metrics()

    class LotseLoss(BaseLoss):
        def __init__(self, args, trainer):
            super().__init__(args, trainer)
            run.trainer = trainer
            owners = run.hooks("loss")
            if len(owners) != 1:
                raise RuntimeError(f"the Lotse loss needs exactly one loss module, this run has {len(owners)}")
            self.owner = owners[0]

        def __call__(self, outputs, labels, *, num_items_in_batch=None, loss_scale=None, **kwargs):
            if self.trainer is not None and self.trainer.template.sequence_parallel_size > 1:
                raise RuntimeError("the Lotse loss does not support sequence parallelism")
            return self.owner.loss(self.trainer, outputs, labels, num_items_in_batch=num_items_in_batch,
                                   loss_scale=loss_scale)

    optimizers_map[NAME] = LotseOptimizer
    callbacks_map[NAME] = LotseCallback
    loss_map[NAME] = LotseLoss


def needs(run_plan: dict) -> dict:
    """Which of the three names the run uses: `{"optimizer": bool, "callback": bool, "loss": bool}`. Every run with a
    runtime module gets the callback, which also hands the modules' metrics to the training log."""
    from . import modules
    active = [code.Runtime for _id, code, _settings in modules.active(run_plan) if hasattr(code, "Runtime")]
    return {"optimizer": any(hasattr(c, "setup_optimizer") for c in active),
            "callback": bool(active),
            "loss": any(hasattr(c, "loss") for c in active)}
