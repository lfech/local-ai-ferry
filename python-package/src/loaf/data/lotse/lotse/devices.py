"""Where the math of a step runs: on the GPU when there is one and the work fits, else on the CPU."""

import torch


def math_device(needed_bytes: int = 0, share: float = 0.5) -> str:
    """`cuda` when a GPU is visible and `needed_bytes` fit into `share` of its free memory, else `cpu`.

    The steps before and after a run call it when the training has left the GPU, so the free memory is the GPU's.
    """
    if not torch.cuda.is_available():
        return "cpu"
    free, _total = torch.cuda.mem_get_info()
    return "cuda" if needed_bytes <= share * free else "cpu"


def factor_bytes(factors: dict) -> int:
    """The memory that reference statistics take in float32."""
    total = 0
    for pair in factors.values():
        for f in pair.values():
            total += 4 * (f.vecs.numel() + f.vals.numel() + f.diag.numel())
    return total
