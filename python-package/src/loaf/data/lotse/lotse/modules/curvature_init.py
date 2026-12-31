"""M11 curvature-init: LoRA's A starts along the training gradient whitened by the reference curvature (ULoRA)."""

import math
import os

import torch

from ..runtime import Module, is_main, lora_layers, unwrap

ID = "curvature-init"
MAX_LENGTH = 512


def power(factor, x: torch.Tensor, exponent: float, damping: float) -> torch.Tensor:
    """(F + ε I)^exponent x for x of shape n × m, ε = damping · the mean eigenvalue of F.

    F is the factor's top-k eigen-directions U diag(e) Uᵀ plus the rest of its trace spread evenly over the other
    n − k directions: F ≈ U diag(e) Uᵀ + λ (I − U Uᵀ), λ = Σ diag / (n − k). In that form every power is closed:
    U ((e + ε)^p − (λ + ε)^p) Uᵀ x + (λ + ε)^p x.
    """
    x32 = x.float()
    if exponent == 0:
        return x32
    n, k = factor.vecs.shape
    eps = damping * factor.mean
    rest = factor.diag.float().sum() / (n - k) if n > k else factor.diag.new_zeros(())
    base = (rest + eps).pow(exponent)  # a device scalar: no read-back
    top = (factor.vals.float() + eps).pow(exponent) - base
    u = factor.vecs.float()
    return u @ (top[:, None] * (u.T @ x32)) + base * x32


def precondition(gradient: torch.Tensor, sigma, gram, alpha: float, beta: float, damping: float) -> torch.Tensor:
    """P = T^(−α/2) [d_T^(−β/2) ⊙ ∇W ⊙ d_S^(−β/2)] S^(−α/2) of arXiv 2607.26247, Eq. 1, with S = Σ (layer inputs)
    and T = G (output gradients) from the reference statistics, both damped by `damping` times their mean eigenvalue.

    α = 0, β = 0 is the raw gradient (LoRA-One), α = 1 the inverse-square-root whitening (CG-LoRA), α = 2 the K-FAC
    natural gradient; β scales by the diagonals (Adam-like).
    """
    g = gradient.float()
    if beta:
        d_t = (gram.full_diag.float() + damping * gram.mean).pow(-beta / 2)
        d_s = (sigma.full_diag.float() + damping * sigma.mean).pow(-beta / 2)
        g = d_t[:, None] * g * d_s[None, :]
    left = power(gram, g, -alpha / 2, damping)  # T^(−α/2) g
    return power(sigma, left.T, -alpha / 2, damping).T  # · S^(−α/2)


def directions(p: torch.Tensor, rank: int) -> torch.Tensor:
    """The top `rank` right singular vectors of p as rows (r × in): the input directions of its best rank-r part."""
    _u, _s, vh = torch.linalg.svd(p.float(), full_matrices=False)
    return vh[:rank]


def prepare(step):
    """The top right singular vectors of the preconditioned gradient of every layer that may get an adapter, written to
    the work folder; the callback copies them into the adapters before the first step."""
    from .. import data, pre, statistics
    settings = step.plan["modules"][ID]
    texts = data.read_rows(data.swift_datasets(step.arguments), limit=settings["rows"], seed=0)
    if not texts:
        raise ValueError("the curvature-whitened adapter start needs local training datasets with text")
    rank = int(step.arguments.get("lora_rank") or 8)
    model, tokenizer = statistics.load_model(step.plan["model"], step.device)
    factors, _ = statistics.load(step.plan["statistics_file"], step.device)
    layers = statistics.linear_layers(model)
    names = [n for n in (step.plan.get("placement") or layers) if n in layers and n in factors]
    gradients = pre.gradients(model, tokenizer, texts, MAX_LENGTH, names)
    del model
    found = {}
    for name, gradient in gradients.items():
        p = precondition(gradient, factors[name]["in"], factors[name]["out"], settings["alpha"], settings["beta"],
                         settings["damping"])
        found[name] = {"right": directions(p, rank).cpu()}
    path = os.path.join(step.work, "curvature-init.pt")
    torch.save({"rank": rank, "layers": found}, f"{path}.tmp")
    os.replace(f"{path}.tmp", path)
    step.plan["curvature_init_file"] = path
    step.log(f"lotse curvature start: rank {rank}, {len(found)} layers, gradient of {len(texts)} rows")


class Runtime(Module):
    """Writes the start of every adapter before the first step: A₀ along the input directions of the preconditioned
    gradient P (ULoRA, arXiv 2607.26247, Eq. 1), B₀ = 0, so W + s·B₀A₀ = W and training starts at the base model.

        A₀ = V_rᵀ / √3,   B₀ = 0,

    V_r the top r right singular vectors of P. Each row of A₀ has the norm √(1/3) that PEFT's default (Kaiming
    uniform) A has, so the learning rate means what it means for plain LoRA; only A's directions change. The first
    steps then move ΔW = s·dB·A₀ in the input directions where the whitened training gradient is largest.

    Deviation from the paper, which starts with B₀A₀ = −(√d_out/(γ²√r))·P_r, both factors non-zero, and the base
    weight unchanged: there the size of the start step is P's own, and P carries the units of the curvature^(−α/2).
    With the per-token reference statistics (mean output-gradient eigenvalue about 5e-5 on Qwen3-0.6B) the α = 1
    whitening enlarged the gradient about 440 times, and the start step broke the model (first training loss 20.2
    against 3.05; KL 10.8 nats per token after 57 steps). Starting at B₀ = 0 keeps the paper's choice of subspace,
    makes the start independent of the statistics' scale, and keeps the saved adapter equal to the whole change, so
    evaluation, the monitor, the pull-back and grafting need nothing else (system engineer decision of 2026-12-31;
    the paper's start size γ has no setting). Further interpretations and deviations:
    - S and T are Σ and G of the reference statistics on general text, not the covariances of the initialization
      batch, so the whitening damps the directions that general text uses (Lotse's purpose). Only the gradient
      ∇W L comes from the training rows (`rows`, mean next-token loss per token; the paper names no batch size).
    - The paper truncates S and T to their top r + oversample eigen-directions (Rayleigh-Ritz) and drops the rest;
      Lotse keeps the rest at its mean eigenvalue (`power`), so P is defined on the whole space.
    - The cross-entropy correction Φ of the paper (output-space curvature of the logits) is left out: the adapted
      layers are inner layers, and G already is the curvature of their outputs.
    - ULoRA-Auto (α, β per layer from spectral statistics) is not implemented: the paper does not define the
      projected covariances that its β* needs. α = 1, β = 0 (CG-LoRA) is the default.
    - The damping ε (the paper's unnamed stabilizers) is `damping` times the factor's mean eigenvalue.
    Nothing is written when training resumes from a checkpoint (global step > 0).
    """

    def on_train_begin(self, trainer, model):
        if getattr(getattr(trainer, "state", None), "global_step", 0):
            return
        document = torch.load(self.run.plan["curvature_init_file"], map_location="cpu", weights_only=True)
        written = 0
        for name, (a, b, _scale) in lora_layers(unwrap(model)).items():
            start = document["layers"].get(name)
            if start is None:
                continue
            rank = a.shape[0]
            if rank > start["right"].shape[0]:
                raise RuntimeError(f"curvature-init prepared rank {start['right'].shape[0]} for {name}, the adapter "
                                   f"has rank {rank}")
            with torch.no_grad():
                a.copy_((start["right"][:rank] / math.sqrt(3)).to(a.device, a.dtype))
                b.zero_()
            written += 1
        if is_main():
            print(f"lotse curvature start: {written} adapters start along the whitened gradient's input directions")
