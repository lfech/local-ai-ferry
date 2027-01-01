"""Kronecker factors of the side-effect price: input second moments Σ and output-gradient second moments G per layer.

Forgetting of a linear layer `W` (out × in) under a change `ΔW` is priced, as in the subspace study and in
arXiv 2612.02912, by the K-FAC form

    cost(ΔW) = ½ tr(G ΔW Σ ΔWᵀ)      (nats per token, to second order)

A factor (Σ or G) is stored as its top eigen-directions plus a diagonal for the rest:

    F ≈ U diag(e) Uᵀ + diag(d)

which keeps a factor of a 3072-wide layer at a few hundred KiB and makes every inverse a small Woodbury solve.
"""

from dataclasses import dataclass

import torch


@dataclass
class Factor:
    vecs: torch.Tensor  # n × k, orthonormal columns, by falling eigenvalue
    vals: torch.Tensor  # k, ≥ 0
    diag: torch.Tensor  # n, the diagonal of what the k directions leave, ≥ 0
    trace: float  # the trace of the full matrix

    @staticmethod
    def from_matrix(matrix: torch.Tensor, rank: int) -> "Factor":
        """The factor of a symmetric positive semi-definite matrix, with its `rank` strongest directions."""
        matrix = matrix.double()
        matrix = (matrix + matrix.T) / 2
        vals, vecs = torch.linalg.eigh(matrix)
        rank = min(rank, matrix.shape[0])
        vals, vecs = vals.flip(0)[:rank].clamp_min(0), vecs.flip(1)[:, :rank]
        diag = (matrix.diagonal() - (vecs * vecs) @ vals).clamp_min(0)
        return Factor(vecs.float().contiguous(), vals.float(), diag.float(), float(matrix.diagonal().sum()))

    @staticmethod
    def load(entry: dict, device=None) -> "Factor":
        return Factor(entry["vecs"].float().to(device), entry["vals"].float().to(device),
                      entry["diag"].float().to(device), float(entry["trace"]))

    def save(self) -> dict:
        return {"vecs": self.vecs.half().cpu(), "vals": self.vals.cpu(), "diag": self.diag.cpu(), "trace": self.trace}

    @property
    def size(self) -> int:
        return self.vecs.shape[0]

    @property
    def mean(self) -> float:
        """The mean eigenvalue: the scale that makes strengths comparable between layers."""
        return max(self.trace / self.size, 1e-30)

    def to(self, device) -> "Factor":
        return Factor(self.vecs.to(device), self.vals.to(device), self.diag.to(device), self.trace)

    def apply(self, x: torch.Tensor) -> torch.Tensor:
        """F x for x of shape n × m."""
        x32 = x.float()
        return (self.vecs @ (self.vals[:, None] * (self.vecs.T @ x32)) + self.diag[:, None] * x32).to(x.dtype)

    def directions(self, energy: float, limit: int) -> torch.Tensor:
        """The strongest directions (n × j) that hold `energy` of the trace, at most `limit` and the stored rank."""
        if energy <= 0 or limit <= 0 or self.trace <= 0:
            return self.vecs[:, :0]
        share = torch.cumsum(self.vals, 0) / self.trace
        count = int((share < energy).sum()) + 1
        return self.vecs[:, :min(count, limit, self.vecs.shape[1])]

    @property
    def full_diag(self) -> torch.Tensor:
        """The diagonal of the whole matrix."""
        return (self.vecs * self.vecs) @ self.vals + self.diag

    def solve(self, x: torch.Tensor, strength: float, normalized: bool = True) -> torch.Tensor:
        """(I + strength · F / mean)⁻¹ x for x of shape n × m, by the Woodbury identity; without `normalized`
        (I + strength · F)⁻¹ x.

        `strength` 0 returns x; large values pull the directions in which F is large towards zero.
        """
        if strength == 0:
            return x
        x32 = x.float()
        scale = strength / self.mean if normalized else strength
        base = 1.0 + scale * self.diag  # n
        inner = self.vecs / base[:, None]  # D⁻¹ U
        small = torch.diag(1.0 / (scale * self.vals).clamp_min(1e-12)) + self.vecs.T @ inner
        y = x32 / base[:, None]
        y = y - inner @ torch.linalg.solve(small, self.vecs.T @ y)
        return y.to(x.dtype)


def price(delta: torch.Tensor, sigma: Factor, g: Factor) -> torch.Tensor:
    """½ tr(G ΔW Σ ΔWᵀ) for ΔW of shape out × in: the predicted KL divergence per token, as a tensor on the device."""
    d = delta.float()
    right = sigma.apply(d.T).T  # ΔW Σ
    left = g.apply(right)  # G ΔW Σ
    return 0.5 * (left * d).sum()


def lora_price(b: torch.Tensor, a: torch.Tensor, scale: float, sigma: Factor, g: Factor) -> torch.Tensor:
    """The same for ΔW = scale · B A, without forming ΔW: ½ s² tr((Bᵀ G B)(A Σ Aᵀ))."""
    b32, a32 = b.float(), a.float()
    return 0.5 * scale * scale * ((b32.T @ g.apply(b32)) * (a32 @ sigma.apply(a32.T))).sum()


def cost(delta: torch.Tensor, sigma: Factor, g: Factor) -> float:
    return float(price(delta, sigma, g))


def lora_cost(b: torch.Tensor, a: torch.Tensor, scale: float, sigma: Factor, g: Factor) -> float:
    return float(lora_price(b, a, scale, sigma, g))
