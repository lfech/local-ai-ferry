"""M13 step-search: the optimizer's direction, the step length from extra loss evaluations on the same batch (ZFO)."""

import contextlib
import math

import torch

from ..runtime import Module, unwrap

ID = "step-search"


# ---------------------------------------------------------------- the local models (maximization, as in the paper)

def _taylor2(f0, d1, d2, bound):
    """argmax over [0, bound] of T₂(x) = f0 + d1·x + ½·d2·x²: the endpoints and, inside, the stationary point −d1/d2."""
    candidates = [0.0, bound]
    if abs(d2) > 1e-12 and 0.0 <= -d1 / d2 <= bound:
        candidates.append(-d1 / d2)
    return max(candidates, key=lambda x: f0 + d1 * x + 0.5 * d2 * x * x)


def _pade2(f0, d1, d2, bound):
    """argmax over the endpoints of P₂(x) = f0 + d1·x / (1 + q·x), q = −d2 / (2·d1), or None when the model is
    ill-defined or has its pole in [0, bound]; the paper then falls back to T₂."""
    if not all(math.isfinite(v) for v in (f0, d1, d2)) or abs(d1) < 1e-12:
        return None
    q = -d2 / (2.0 * d1)
    if not math.isfinite(q) or 1.0 + q * bound < 1e-9:
        return None
    end = f0 + d1 * bound / (1.0 + q * bound)
    return bound if end >= f0 else 0.0


def select(model: str, f0: float, f_plus: float, d1: float, d2: float, bound: float) -> float:
    """The step multiplier x ∈ [0, bound] that maximizes the chosen local model of φ along the step (arXiv 2610.02190,
    Algorithm 1, steps 6–10, with the safeguards of the authors' released selector): without curvature, the end
    whose probe is better; a Padé model with a pole falls back to Taylor 2."""
    if abs(d2) < 1e-14:
        return bound if f_plus >= f0 else 0.0
    step = _pade2(f0, d1, d2, bound) if model == "pade2" else None
    if step is None:
        step = _taylor2(f0, d1, d2, bound)
    return min(max(float(step), 0.0), bound)


# ---------------------------------------------------------------- the runtime

def _rng_state(device):
    state = {"cpu": torch.get_rng_state()}
    if device.type == "cuda":
        state["cuda"] = torch.cuda.get_rng_state(device)
    return state


def _set_rng_state(state, device):
    torch.set_rng_state(state["cpu"])
    if "cuda" in state:
        torch.cuda.set_rng_state(state["cuda"], device)


class Runtime(Module):
    """ZFO (arXiv 2610.02190): the base optimizer proposes the displacement d = θ̂ − θ; the step is θ + x·d with
    x ∈ [0, β] chosen from a local model of the loss along d on the same batch. In the paper's coordinates (z = d/‖d‖,
    s = x·‖d‖, search radius R = β‖d‖, probes at s = ±ε) the Taylor 2 model is T₂(s) = φ(0) + a·s + ½·b·s² with
    b = (φ(ε) − 2φ(0) + φ(−ε)) / ε², where φ is minus the batch loss; its maximizer on [0, R] is an endpoint or −a/b.

    MS-SWIFT gives no closure over the batch, so the module captures the inputs of the step's training forward passes
    (all micro-batches of gradient accumulation) with a forward pre-hook on the model, and replays them with the same
    random state, so dropout draws the same masks as in the training forward. The batch loss is the model's own
    token-mean cross-entropy over all micro-batches (MS-SWIFT's default SFT and PT loss).

    Deviations from the paper, all because the bridge exposes neither the training forward's loss nor the gradient
    before clipping: φ(0) is evaluated again (three forward passes per step instead of two), and the slope a is the
    central difference (φ(ε) − φ(−ε)) / 2ε instead of the backward pass's ⟨∇F, z⟩. The trainer's gradient is clipped
    and scaled for gradient accumulation, so it does not share a scale with the evaluated loss; the difference
    quotient does. Without an independent slope, the third-order models (Taylor 3, Padé 3) are not available.
    Defaults: ε = 1e-3 (Table 4), β = 3 (the paper's "simple initial choice", Appendix C.2), Taylor 2 (the default of
    the authors' code). Needs float32 trained weights: a probe of size ε does not survive rounding to bfloat16.
    Where the authors' code raises on a non-finite probe, Lotse keeps the optimizer's own step (x = 1).
    """

    def setup_optimizer(self, model, optimizer):
        self.model = unwrap(model)
        self.params = [p for group in optimizer.param_groups for p in group["params"] if p.requires_grad]
        low = sorted({str(p.dtype) for p in self.params if p.dtype not in (torch.float32, torch.float64)})
        if low:
            raise RuntimeError(f"step-search needs float32 trained weights; this run trains {', '.join(low)} weights, "
                               "whose rounding is larger than the probe")
        self.device = self.params[0].device
        self.batches = []  # (keyword arguments of a training forward, random state before it)
        self.before = []
        self.hook = self.model.register_forward_pre_hook(self._capture, with_kwargs=True)

    def _capture(self, module, args, kwargs):
        """Keep the inputs of every training forward pass (grad enabled, training mode) until the next step."""
        if module.training and torch.is_grad_enabled():
            if args:
                raise RuntimeError("step-search expects the model to be called with keyword arguments")
            self.batches.append((dict(kwargs), _rng_state(self.device)))

    @torch.no_grad()
    def before_step(self):
        self.before = [p.detach().clone() for p in self.params]

    @torch.no_grad()
    def loss_tensor(self):
        """The token-mean loss of the captured micro-batches at the current weights, summed over all processes, as a
        0-dim float64 tensor on the device (no host read)."""
        trainer = self.run.trainer
        context = trainer.compute_loss_context_manager() if trainer is not None else contextlib.nullcontext()
        total = torch.zeros(2, dtype=torch.float64, device=self.device)
        with context:
            for kwargs, state in self.batches:
                labels = kwargs.get("labels")
                if labels is None:
                    raise RuntimeError("step-search evaluates the model's own loss, but this run computes its loss "
                                       "outside the model (loss_scale, loss_type, channel or DFT loss)")
                _set_rng_state(state, self.device)
                loss = self.model(**kwargs).loss
                count = (labels[..., 1:] != -100).sum()
                total[0] += loss.double() * count
                total[1] += count
        if torch.distributed.is_available() and torch.distributed.is_initialized():
            torch.distributed.all_reduce(total)
        return total[0] / total[1]

    def batch_loss(self) -> float:
        """`loss_tensor` read on the host."""
        return float(self.loss_tensor())

    @torch.no_grad()
    def place(self, x, displacement):
        """θ = θ_start + x·d for every trained weight; `x` is a number or a 0-dim tensor on the device."""
        torch._foreach_copy_(self.params, torch._foreach_add(self.before, torch._foreach_mul(displacement, x)))

    @torch.no_grad()
    def after_step(self):
        """The probes run with the probe distance as a device tensor; the step rule then reads the norm of d, the
        probe distance and the three losses in one transfer, the only host read of the step."""
        if not self.batches:
            raise RuntimeError("step-search saw no training forward pass before this step")
        displacement = torch._foreach_sub([p.detach() for p in self.params], self.before)
        norm = torch.stack([n.float() for n in torch._foreach_norm(displacement)]).norm()
        state = _rng_state(self.device)
        epsilon, bound = self.settings["epsilon"], self.settings["bound"]
        h = epsilon / norm.clamp_min(1e-30)  # the probe distance ε in multiples of d
        losses = []
        for x in (0.0, h, -h):
            self.place(x, displacement)
            losses.append(self.loss_tensor())
        norm, h, loss0, loss_plus, loss_minus = torch.stack([norm.double(), h.double(), *losses]).tolist()
        if norm < 1e-20:  # no step to scale: keep the optimizer's
            x = 1.0
        else:
            f0, f_plus, f_minus = -loss0, -loss_plus, -loss_minus  # φ = minus the loss: the paper maximizes
            d1 = (f_plus - f_minus) / (2 * h)
            d2 = (f_plus - 2 * f0 + f_minus) / (h * h)
            x = select(self.settings["model"], f0, f_plus, d1, d2, bound) if math.isfinite(d1 + d2) else 1.0
        self.place(x, displacement)
        _set_rng_state(state, self.device)
        self.batches, self.before = [], []
        self.run.metric("step_multiplier", x)
