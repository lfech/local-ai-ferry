"""M12 component-lr: every rank-one component of a LoRA adapter gets its own effective learning rate (AnLR-LoRA)."""

import math

import torch

from ..runtime import Module, lora_layers, unwrap

ID = "component-lr"


def velocity(a, b, grad_a, grad_b):
    """ν_k = ‖(∇_B L)_{:,k} A_{k,:} + B_{:,k} (∇_A L)_{k,:}‖_F for every component k (arXiv 2609.05885, Eq. 5).

    With u = ∇B[:,k], v = A[k,:], w = B[:,k], z = ∇A[k,:]: ‖u vᵀ + w zᵀ‖² = ‖u‖²‖v‖² + ‖w‖²‖z‖² + 2 (u·w)(v·z), so no
    out×in matrix is formed. A is r×in, B out×r; leading dimensions stack layers of the same shapes.
    """
    a, b, grad_a, grad_b = a.float(), b.float(), grad_a.float(), grad_b.float()
    square = (grad_b.square().sum(-2) * a.square().sum(-1) + b.square().sum(-2) * grad_a.square().sum(-1)
              + 2 * (grad_b * b).sum(-2) * (a * grad_a).sum(-1))
    return square.clamp_min(0).sqrt()


def adam_snr(m, v, step, eps, betas, rows: bool):
    """The per-component Adam signal-to-noise ratio (Eq. 6): the 2-norm over a row of A (`rows`) or a column of B of
    |m̂| / (√v̂ + ε), with Adam's bias-corrected moments m̂ = m / (1 − β₁ᵗ), v̂ = v / (1 − β₂ᵗ). Returns the squared
    norms, one per component. The last two dimensions are the weight's; `step` broadcasts over the leading ones."""
    m_hat = m.float() / (1 - betas[0] ** step)
    v_hat = v.float() / (1 - betas[1] ** step)
    snr = m_hat.abs() / (v_hat.sqrt() + eps)
    return snr.square().sum(-1 if rows else -2)


def multipliers(nu_bar, snr, alpha: float, beta: float, kappa: float):
    """s_k from Eq. 7 and Algorithm 1, steps 10–14, over the last dimension (the components of one layer): both
    signals divided by their mean over the layer, log s = α log(1/ν̃) + β log s̃nr, clamped to [−log κ, log κ],
    exponentiated and divided by the mean, so that the mean of s over the layer is 1. A layer whose signals have no
    positive finite mean keeps s = 1. Stays on the device: no value is read on the host."""
    mean_nu, mean_snr = nu_bar.mean(-1, keepdim=True), snr.mean(-1, keepdim=True)
    valid = torch.isfinite(mean_nu) & (mean_nu > 0) & torch.isfinite(mean_snr) & (mean_snr > 0)
    tiny = torch.finfo(torch.float32).tiny
    nu_tilde = (nu_bar / mean_nu).clamp_min(tiny)
    snr_tilde = (snr / mean_snr).clamp_min(tiny)
    log_s = (alpha * torch.log(1 / nu_tilde) + beta * torch.log(snr_tilde)).clamp(-math.log(kappa), math.log(kappa))
    s = log_s.exp()
    return torch.where(valid, s / s.mean(-1, keepdim=True), torch.ones_like(s))


def _steps(states, device):
    """Adam's step counts of `states` as one float tensor on `device`: from the host when torch keeps them there (the
    default), without a device read otherwise (capturable optimizers keep them on the device)."""
    counts = [state["step"] for state in states]
    if all(not torch.is_tensor(c) or c.device.type == "cpu" for c in counts):
        return torch.tensor([float(c) for c in counts], device=device)
    return torch.stack([c.to(device, torch.float32) for c in counts])


class Runtime(Module):
    """AnLR-LoRA (arXiv 2609.05885): after each AdamW step, the change of rank-one component k = (A_{k,:}, B_{:,k}) is
    scaled by s_k (post-step delta scaling, Eq. 9): θ_k ← θ_k + s_k (θ̂_k − θ_k), which equals AdamW with the learning
    rate s_k·η for that component (Proposition 2); Adam's moments stay unchanged. s_k comes from the EMA of the
    component's function-space velocity (slow components gain) and its Adam SNR (reliable components gain), and has
    mean 1 in every adapted layer, so the layer's learning-rate budget stays the same. Before `warmup` steps, s = 1.

    Defaults follow the paper's implementation details (α = 2, β = 1, κ = 3). The paper does not state the EMA
    coefficient ρ or the warmup length; it swept ρ ∈ {0.9 … 0.999} and T_warm ∈ {500 … 4000} with stable results, and
    Lotse takes ρ = 0.9 and T_warm = 500. The per-module normalization of ν̄ and snr is not written out in the paper;
    Lotse divides by the arithmetic mean, as it does for the final mean normalization of s.
    Needs an Adam-type base optimizer (its moments are read).

    The step runs on the device without a host read: layers of the same shapes and optimizer settings are stacked and
    computed together, and the spread s_max / s_min is logged as a tensor.
    """

    def setup_optimizer(self, model, optimizer):
        adapters = lora_layers(unwrap(model))
        if not adapters:
            raise RuntimeError("component-lr: the model has no LoRA adapter")
        group_of = {id(p): g for g in optimizer.param_groups for p in g["params"]}
        self.layers = []  # (A, B, group of A, group of B)
        for name, (a, b, _scale) in sorted(adapters.items()):
            if a.requires_grad and b.requires_grad and id(a) in group_of and id(b) in group_of:
                for group in (group_of[id(a)], group_of[id(b)]):
                    if "betas" not in group or "eps" not in group:
                        raise RuntimeError("component-lr reads Adam's moments; the base optimizer is not Adam-type")
                self.layers.append((a, b, group_of[id(a)], group_of[id(b)]))
        if not self.layers:
            raise RuntimeError("component-lr: no LoRA adapter trains in this run")
        self.optimizer = optimizer
        self.nu_bar = [torch.zeros(a.shape[0], device=a.device) for a, _b, _ga, _gb in self.layers]
        self.step = 0
        self.before = []

    @torch.no_grad()
    def before_step(self):
        self.before = [(a.detach().clone(), b.detach().clone()) for a, b, _ga, _gb in self.layers]

    def _batches(self, indices):
        """`indices` of layers grouped by everything a stacked computation needs to share."""
        found = {}
        for i in indices:
            a, b, group_a, group_b = self.layers[i]
            key = (a.shape, b.shape, a.dtype, b.dtype, a.device, group_a["eps"], tuple(group_a["betas"]),
                   group_b["eps"], tuple(group_b["betas"]))
            found.setdefault(key, []).append(i)
        return list(found.values())

    @torch.no_grad()
    def after_step(self):
        self.step += 1
        rho = self.settings["ema"]
        live = [i for i, (a, b, _ga, _gb) in enumerate(self.layers) if a.grad is not None and b.grad is not None]
        if not live:
            self.before = []
            return
        # The velocity at the parameters of this step, θ^(t), before the update (Algorithm 1, step 7), and its EMA.
        velocities = {}
        for batch in self._batches(live):
            a0 = torch.stack([self.before[i][0] for i in batch])
            b0 = torch.stack([self.before[i][1] for i in batch])
            grad_a = torch.stack([self.layers[i][0].grad for i in batch])
            grad_b = torch.stack([self.layers[i][1].grad for i in batch])
            velocities.update(zip(batch, velocity(a0, b0, grad_a, grad_b).unbind(0)))
        nu_bar = [self.nu_bar[i] for i in live]
        torch._foreach_mul_(nu_bar, rho)
        torch._foreach_add_(nu_bar, [velocities[i] for i in live], alpha=1 - rho)
        if self.step <= self.settings["warmup"]:
            self.before = []
            return
        state = self.optimizer.state
        ready = [i for i in live if "exp_avg" in state.get(self.layers[i][0], {})
                 and "exp_avg" in state.get(self.layers[i][1], {})]
        spreads, targets, values = [], [], []
        for batch in self._batches(ready):
            a, _b, group_a, group_b = self.layers[batch[0]]
            states_a = [state[self.layers[i][0]] for i in batch]
            states_b = [state[self.layers[i][1]] for i in batch]
            step_a = _steps(states_a, a.device)[:, None, None]
            step_b = _steps(states_b, a.device)[:, None, None]
            snr = (adam_snr(torch.stack([s["exp_avg"] for s in states_a]),
                            torch.stack([s["exp_avg_sq"] for s in states_a]),
                            step_a, group_a["eps"], group_a["betas"], rows=True)
                   + adam_snr(torch.stack([s["exp_avg"] for s in states_b]),
                              torch.stack([s["exp_avg_sq"] for s in states_b]),
                              step_b, group_b["eps"], group_b["betas"], rows=False)).sqrt()
            s = multipliers(torch.stack([self.nu_bar[i] for i in batch]), snr, self.settings["alpha"],
                            self.settings["beta"], self.settings["kappa"])
            # θ_k ← θ_k + s_k (θ̂_k − θ_k): rows of A, columns of B.
            for which, scale in ((0, s[:, :, None]), (1, s[:, None, :])):
                start = torch.stack([self.before[i][which] for i in batch]).float()
                now = torch.stack([self.layers[i][which] for i in batch]).float()
                moved = (start + scale * (now - start)).to(self.layers[batch[0]][which].dtype)
                targets.extend(self.layers[i][which] for i in batch)
                values.extend(moved.unbind(0))
            spreads.append(s.amax(-1) / s.amin(-1))
        if targets:
            torch._foreach_copy_(targets, values)
        self.before = []
        if spreads:
            self.run.metric("component_lr_spread", torch.cat(spreads).mean())
