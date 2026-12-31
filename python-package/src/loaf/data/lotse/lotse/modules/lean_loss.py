"""lean-loss: the training loss without the positions × vocabulary logits (Cut Cross-Entropy, arXiv 2411.09009),
so that a run fits without gradient checkpointing. The arithmetic is in `lotse.lean`."""

from .. import lean
from ..runtime import Module, is_main, unwrap

ID = "lean-loss"
# Loss scales whose weights are only 0 and 1: MS-SWIFT turns them into labels and passes no loss_scale tensor. A
# weighted loss scale makes MS-SWIFT take its own per-token loss of the logits before the Lotse loss runs.
BINARY_LOSS_SCALES = ("default", "all", "last_round", "ignore_empty_think")


def _is_true(value) -> bool:
    return str(value).lower() in ("true", "1", "yes")


def prepare(step):
    """Refuses the MS-SWIFT options that read the full logits, and switches gradient checkpointing off unless the
    configuration keeps it."""
    given = step.arguments
    problems = [f"--{name} reads the full logits" for name in ("enable_dft_loss", "enable_channel_loss")
                if _is_true(given.get(name))]
    scale = given.get("loss_scale")
    if scale is not None and scale not in BINARY_LOSS_SCALES:
        problems.append(f"--loss_scale {scale} weights tokens through the full logits; lean-loss works with "
                        f"{', '.join(BINARY_LOSS_SCALES)}")
    if problems:
        raise ValueError("lean-loss cannot run: " + "; ".join(problems))
    if step.plan["modules"][ID]["checkpointing"] == "off":
        step.set("gradient_checkpointing", "false")
        step.log("lotse lean-loss: gradient checkpointing off (the logits no longer need the memory)")


class Runtime(Module):
    """Bypasses the output head while the model trains and computes the cross-entropy in chunks of positions.

    The loss hook belongs to this module only when no loss-slot module (today only an admin plugin's) is chosen;
    such a module's per-token loss goes through `lotse.lean` (the `token_weights` form always does), so lean-loss
    combines with it.
    """

    def __init__(self, run, settings):
        super().__init__(run, settings)
        from .. import manifest
        by_id = manifest.by_id()
        self.owns_loss = not any(by_id[m]["slot"] == "loss" for m in run.plan.get("modules", {}))

    def __getattribute__(self, name):
        # `loss` is visible only when this module owns the loss, so the bridge finds exactly one loss owner.
        if name == "loss" and not object.__getattribute__(self, "owns_loss"):
            raise AttributeError("loss belongs to the run's loss module")
        return object.__getattribute__(self, name)

    def on_train_begin(self, trainer, model):
        head = lean.install(unwrap(model), self.settings["chunk"])
        if is_main():
            print(f"lotse lean-loss: output head bypassed in training, {head.chunk} positions per chunk")

    def on_train_end(self, trainer, model, state):
        lean.remove()

    def loss(self, trainer, outputs, labels, num_items_in_batch=None, loss_scale=None):
        """MS-SWIFT's default loss: the token mean of the cross-entropy over labels != -100."""
        token_loss = lean.per_token_loss(outputs, labels, self.run)
        return lean.mean_loss(token_loss, labels, num_items_in_batch, loss_scale)
