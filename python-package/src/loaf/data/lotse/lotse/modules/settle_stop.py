"""M21 settle-stop: freeze each trained matrix once its gradient has settled and end the run when all have
(GradES, arXiv 2509.01842), or when the measured forgetting passes a budget (with the monitor)."""

import torch

from ..runtime import Module, lora_layers, trained_linears, unwrap

ID = "settle-stop"


def prepare(step):
    """Checks before training that a forgetting budget has the monitor to measure it."""
    from ..config import ConfigError
    settings = step.plan["modules"][ID]
    if settings["kl_budget"] > 0 and "monitor" not in step.plan["modules"]:
        raise ConfigError(["settle-stop: a forgetting budget needs the side-effect monitor (monitor) in the run"])


class Runtime(Module):
    """GradES watches the element-wise L1 norm of each weight matrix's gradient and freezes the matrix when it falls
    below a threshold after a share α of the run. The paper's threshold is absolute (τ = 0.023 for its models);
    Lotse uses a scale-free variant: a matrix settles when its mean absolute gradient, smoothed over the steps, falls
    below `ratio` × the largest smoothed value it had. For LoRA a matrix is an adapted layer's pair A, B; for full
    training the layer's weight. A frozen matrix gets no more gradient (requires_grad off, so the optimizer skips it)
    but still passes gradients to the layers before it.

    The norms are kept on the device every step; the decision is read on the host every `every` steps only.
    """

    def on_train_begin(self, trainer, model):
        model = unwrap(model)
        lora = lora_layers(model)
        if lora:
            self.groups = {name: [a, b] for name, (a, b, _scale) in lora.items()}
        else:
            self.groups = {name: [w] for name, w in trained_linears(model).items()}
        self.names = list(self.groups)
        self.params = [p for name in self.names for p in self.groups[name]]
        self.owner = torch.tensor([i for i, name in enumerate(self.names) for _p in self.groups[name]])
        self.sizes = torch.tensor([float(sum(p.numel() for p in self.groups[name])) for name in self.names])
        device = self.params[0].device if self.params else torch.device("cpu")
        self.owner, self.sizes = self.owner.to(device), self.sizes.to(device)
        self.smooth = torch.zeros(len(self.names), device=device)
        self.peak = torch.zeros(len(self.names), device=device)
        self.frozen = [False] * len(self.names)
        self.total = max(1, int(trainer.state.max_steps))
        self.every = self.settings["every"] or max(1, int(trainer.args.logging_steps))
        self.steps = 0
        # The gradients are read just before the optimizer steps (the trainer zeroes them before on_step_end).
        optimizer = getattr(trainer.optimizer, "optimizer", trainer.optimizer)
        self.handle = optimizer.register_step_pre_hook(lambda _optimizer, _args, _kwargs: self.observe())

    @torch.no_grad()
    def observe(self):
        """Adds this step's gradients to the smoothed per-matrix mean |g| (device only)."""
        live = [p for p in self.params if p.grad is not None]
        if not live:
            return
        index = [i for i, p in enumerate(self.params) if p.grad is not None]
        norms = torch.stack([n.float() for n in torch._foreach_norm([p.grad for p in live], 1)])
        sums = torch.zeros(len(self.names), device=self.smooth.device).index_add_(0, self.owner[index], norms)
        mean = sums / self.sizes
        beta = self.settings["smoothing"]
        observed = torch.zeros(len(self.names), dtype=torch.bool, device=self.smooth.device)
        observed[self.owner[index]] = True
        first = getattr(self, "steps_seen", 0) == 0
        updated = mean if first else beta * self.smooth + (1 - beta) * mean
        self.smooth = torch.where(observed, updated, self.smooth)
        self.peak = torch.maximum(self.peak, self.smooth)
        self.steps_seen = getattr(self, "steps_seen", 0) + 1

    def on_step_end(self, trainer, model, state):
        self.steps += 1
        if self.steps % self.every:
            return
        if self.steps < self.settings["start"] * self.total:
            return
        settled = (self.smooth <= self.settings["ratio"] * self.peak) & (self.peak > 0)
        settled = settled.tolist()  # the only host read: every `every` steps
        newly = [i for i, s in enumerate(settled) if s and not self.frozen[i]]
        for i in newly:
            self.frozen[i] = True
            for p in self.groups[self.names[i]]:
                p.requires_grad_(False)
                p.grad = None
        share = sum(self.frozen) / max(1, len(self.frozen))
        self.run.metric("frozen_share", share)
        reason = None
        if self.names and all(self.frozen):
            reason = "every trained matrix has settled"
        budget = self.settings["kl_budget"]
        if budget > 0 and self.run.state.get("kl") is not None and float(self.run.state["kl"]) > budget:
            reason = f"the measured forgetting passed the budget of {budget:g} nats"
        if reason:
            self.run.request_stop(f"settle-stop at step {state.global_step}: {reason}")

    def on_train_end(self, trainer, model, state):
        self.handle.remove()
        self.run.metric("frozen_share", sum(self.frozen) / max(1, len(self.frozen)))
