"""Lotse's plugin API, version 1: what a module's hooks see of a training, the same on every backend.

A module (`lotse.modules`) or admin plugin (`lotse.plugins`) is written once against this API; each backend's shim
(`lotse.shims.<name>`) provides it (docs/proposals/lotse-backend.md, section 3.5).

- `prepare(step)` and `finish(step)` run in the launcher, unchanged (`lotse.modules.Prepare`, `Finish`). MS-SWIFT's
  argument names are Lotse's vocabulary for a training; a shim takes the names it implements and refuses the rest.
- The runtime hooks get `ctx`, a `Context`, in the argument where they used to get the trainer, and find the same
  object as `self.run.trainer`. Of it they may use exactly the names of `TRAINER` (and of `args`, `state` and
  `template` only the attributes listed there), plus `OWN`. `tests/test_api.py` checks every module's source.
- Two loss forms: `loss(ctx, outputs, labels, num_items_in_batch, loss_scale)` on backends with autograd, and
  `token_weights(ctx, batch)`, per-token weights in the layout of the per-token loss (0 masks a token), which every
  backend applies in its own cross-entropy. Where a module has both, a backend with autograd uses `loss`.
- Call points, in the order of `lotse.modules.order`: `on_train_begin(ctx, model)` once the model and optimizer
  exist; `setup_optimizer(model, optimizer)` when the optimizer is made; per micro-batch the loss; per optimizer step
  `before_step()` after the backward pass and clipping, the step, `after_step()`, then `on_step_end(ctx, model,
  state)` and the stop check; `on_train_end(ctx, model, state)` before the last save.

This file imports neither torch nor a backend (only the pure `lotse.manifest`), so that the checks run anywhere.
"""

import math
import types

from . import manifest

VERSION = 1

# The trainer's names that hooks may use through `ctx`; for `args`, `state` and `template` the attributes of them
# that the API includes (None: the object itself is the API, a torch module or optimizer, a context manager).
TRAINER = {
    "args": ("logging_steps", "output_dir"),
    "state": ("max_steps", "epoch", "global_step"),
    "template": ("tokenizer",),
    "model": None,
    "optimizer": None,
    "compute_loss_context_manager": None,
    "save_model": None,
}
# What `ctx` adds on every backend; `generate` and `score` work where a generation shim is present.
OWN = ("metric", "request_stop", "backend", "generate", "score")

# The features a backend may have (its shim's CAPABILITIES["features"]) and a module may need (the manifest's `needs`).
FEATURES = manifest.FEATURES
# The manifest's hooks and the methods of a module's `Runtime` that belong to them.
RUNTIME_HOOKS = {"optimizer": ("setup_optimizer", "before_step", "after_step"), "loss": ("loss", "token_weights"),
                 "callback": ("on_train_begin", "on_step_end", "on_train_end")}


class Context:
    """The training as a module's runtime hooks see it. On a Trainer backend (MS-SWIFT, TRL) the names of `TRAINER`
    are the trainer's own; on the engine, `source` is an object with the same names built from the engine's state.
    Any other name is refused, on every backend."""

    def __init__(self, run, backend: str, source, generation=None):
        self.run, self.backend = run, backend
        self._source, self._generation = source, generation

    def __getattr__(self, name):
        if name in TRAINER:
            return getattr(self._source, name)
        raise AttributeError(f"ctx.{name} is not part of Lotse's plugin API (lotse.api: {', '.join(TRAINER)}, "
                             f"{', '.join(OWN)})")

    def metric(self, name: str, value):
        self.run.metric(name, value)

    def request_stop(self, reason: str):
        self.run.request_stop(reason)

    def generate(self, prompts, sampling=None, adapter=None):
        """Texts for `prompts` from the generation shim, with the LoRA adapter of the checkpoint folder `adapter`."""
        return self._generator().generate(prompts, sampling, adapter=adapter)

    def score(self, texts, adapter=None):
        """The log-probabilities of the tokens of `texts`, from the generation shim."""
        return self._generator().score(texts, adapter=adapter)

    def _generator(self):
        if self._generation is None:
            raise RuntimeError(f"ctx.generate and ctx.score need a generation shim, which the backend {self.backend} "
                               f"does not have in this run")
        return self._generation


class Metrics:
    """The modules' values for the training log as `lotse_<name>`, averaged since the last log line; values that are
    not finite are left out. A tensor stays on its device until `flush`, so a module that reports every step costs
    no host sync per step. `sink(name, value)` is the shim's (MS-SWIFT's custom_metrics, TRL's log, the engine's
    writer); without one, outside a training, values are dropped."""

    def __init__(self):
        self.sink = None
        self._pending = {}  # name: (sum, count) of tensor values, on their device

    def add(self, name: str, value):
        if self.sink is None:
            return
        if hasattr(value, "detach"):
            import torch
            value = value.detach().float().reshape(())
            finite = torch.isfinite(value)
            total, count = self._pending.get(name, (0.0, 0.0))
            self._pending[name] = (total + torch.where(finite, value, 0.0), count + finite.float())
        elif math.isfinite(value):
            self.sink(f"lotse_{name}", float(value))

    def flush(self):
        """Hand the means of the tensor values since the last call to the sink: called on the steps that log."""
        pending, self._pending = self._pending, {}
        if self.sink is None:
            return
        for name, (total, count) in pending.items():
            count = float(count)
            if count:
                self.sink(f"lotse_{name}", float(total) / count)


class Dispatcher:
    """Calls a run's hooks at the API's call points; a shim calls this, never a module's hook directly."""

    def __init__(self, run, backend: str):
        self.run, self.backend = run, backend

    def attach(self, trainer, sink, generation=None) -> Context:
        """The context of `trainer`, made once and kept as `run.trainer`; the metrics go to `sink`."""
        ctx = self.run.trainer
        if ctx is None or ctx._source is not trainer:
            ctx = self.run.trainer = Context(self.run, self.backend, trainer, generation)
            self.run.metrics.sink = sink
        return ctx

    def train_begin(self, model):
        for module in self.run.hooks("on_train_begin"):
            module.on_train_begin(self.run.trainer, model)

    def step_end(self, model, state) -> bool:
        """The modules' `on_step_end`; True when one of them asked to stop."""
        for module in self.run.hooks("on_step_end"):
            module.on_step_end(self.run.trainer, model, state)
        return self.run.stop_reason is not None

    def train_end(self, model, state):
        for module in self.run.hooks("on_train_end"):
            module.on_train_end(self.run.trainer, model, state)
        self.run.flush_metrics()

    def wrap_optimizer(self, optimizer, model):
        """`setup_optimizer` of the modules, then `optimizer.step` between their `before_step` and `after_step`."""
        for module in self.run.hooks("setup_optimizer"):
            module.setup_optimizer(model, optimizer)
        before, after = self.run.hooks("before_step"), self.run.hooks("after_step")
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

    def loss_owner(self, autograd: bool = True):
        """`(module, form)` of the run's one loss module: `loss` on a backend with autograd, else `token_weights`."""
        owners, form = (self.run.hooks("loss"), "loss") if autograd else ([], "")
        if not owners:
            owners, form = self.run.hooks("token_weights"), "token_weights"
        if len(owners) != 1:
            raise RuntimeError(f"the Lotse loss needs exactly one loss module, this run has {len(owners)}")
        return owners[0], form

    def loss(self, outputs, labels, num_items_in_batch=None, loss_scale=None):
        """The loss of a Trainer backend: the loss module's own, or the per-token cross-entropy times its
        `token_weights`, reduced as MS-SWIFT does (`lotse.lean.mean_loss`)."""
        owner, form = self.loss_owner()
        if form == "loss":
            return owner.loss(self.run.trainer, outputs, labels, num_items_in_batch=num_items_in_batch,
                              loss_scale=loss_scale)
        from . import lean
        token_loss = lean.per_token_loss(outputs, labels, self.run)
        weights = owner.token_weights(self.run.trainer, {"labels": labels})
        return lean.mean_loss(token_loss * weights.to(token_loss.device), labels, num_items_in_batch, loss_scale)


def uses(plan: dict) -> dict:
    """Which kinds of runtime hook the run's modules have: `{"optimizer": bool, "callback": bool, "loss": bool}`.
    Every run with a runtime module gets the callback, which also hands the modules' metrics to the training log."""
    from . import modules
    active = [code.Runtime for _id, code, _settings in modules.active(plan) if hasattr(code, "Runtime")]
    return {"optimizer": any(hasattr(c, "setup_optimizer") for c in active), "callback": bool(active),
            "loss": any(hasattr(c, "loss") or hasattr(c, "token_weights") for c in active)}


def per_token_loss(outputs, labels):
    """MS-SWIFT's per-token loss (`swift.trainers.per_token_loss_func` in 4.6.2), without importing MS-SWIFT: the
    float32 cross-entropy of the next token at every position, flat over rows × positions, 0 where it is -100."""
    import torch
    from torch.nn import functional as F
    logits = outputs.logits
    rows = labels.shape[0]
    labels = torch.roll(labels, shifts=-1, dims=-1).view(-1)
    logits = logits.reshape(-1, logits.shape[-1])
    labels = labels.to(logits.device)
    valid = (labels != -100).nonzero(as_tuple=True)[0]
    if labels.numel() - valid.numel() > rows:
        # The supervised positions only, before the vocabulary-sized float32 cast, as MS-SWIFT does.
        loss = F.cross_entropy(logits.index_select(0, valid).float(), labels.index_select(0, valid),
                               ignore_index=-100, reduction="none")
        return loss.new_zeros(labels.shape).index_copy_(0, valid, loss)
    return F.cross_entropy(logits.float(), labels, ignore_index=-100, reduction="none")


class LotseCallback:
    """The callback of a Trainer backend (MS-SWIFT, TRL): a shim mixes it in before its framework's
    `TrainerCallback` and sets `self.lotse` (the `Dispatcher`) and `self.trainer`."""

    def on_train_begin(self, args, state, control, model=None, **kwargs):
        self.lotse.train_begin(model or self.trainer.model)

    def on_step_end(self, args, state, control, model=None, **kwargs):
        if self.lotse.step_end(model or self.trainer.model, state) and not control.should_training_stop:
            # A stop request ends the training after this step, with a checkpoint and a log line.
            control.should_training_stop = control.should_save = control.should_log = True
        # The framework's flow callback ran first and decided whether this step logs.
        if control.should_log:
            self.lotse.run.flush_metrics()

    def on_train_end(self, args, state, control, model=None, **kwargs):
        from .runtime import unwrap
        self.lotse.train_end(unwrap(model or self.trainer.model), state)
