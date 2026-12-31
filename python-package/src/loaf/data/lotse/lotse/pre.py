"""Steps before MS-SWIFT starts: M1 placement and the token table of M10. Each returns what the run needs."""

import math
import os

import torch

from . import data, statistics
from .factors import Factor


def token_rows(tokenizer, texts, max_length: int) -> list[list[int]]:
    """The token ids of every text with at least two tokens, cut to `max_length`."""
    rows = [tokenizer(text, add_special_tokens=False)["input_ids"][:max_length] for text in texts]
    return [row for row in rows if len(row) >= 2]


# Elements (logits, or one layer's per-row gradients) that a batched pass holds at once. On the CPU 2^24 (64 MiB in
# fp32, about 110 tokens of Qwen3's vocabulary). On a GPU a share of its free memory at BYTES_PER_ELEMENT each (the
# bf16 logits, their fp32 copy, the softmax and its gradient), never less than on the CPU: the passes before training
# have the GPU to themselves. Short rows share a pass; a row longer than the budget has its own.
LOGITS_BUDGET = 1 << 24
BYTES_PER_ELEMENT = 16
GPU_SHARE = 0.25


def element_budget(device) -> int:
    """The elements one batched pass on `device` may hold at once."""
    device = torch.device(device)
    if device.type != "cuda":
        return LOGITS_BUDGET
    free, _total = torch.cuda.mem_get_info(device)
    return max(LOGITS_BUDGET, int(GPU_SHARE * free) // BYTES_PER_ELEMENT)


def batch_tokens(model, max_length: int) -> int:
    """Padded positions per batch within the element budget for the model's vocabulary. A row longer than that is
    never split: `batches` gives it a pass of its own. `max_length` is kept for the callers."""
    vocabulary = model.get_output_embeddings().weight.shape[0]
    device = next(model.parameters()).device
    return max(1, element_budget(device) // vocabulary)


def batches(rows: list, budget: int, max_rows: int | None = None) -> list[list[int]]:
    """Index groups of consecutive rows whose padded size (rows × longest) stays within `budget` positions, and at
    most `max_rows` rows; a longer row is a group of its own."""
    out, current, width = [], [], 0
    for index, row in enumerate(rows):
        wider = max(width, len(row))
        full = max_rows is not None and len(current) >= max_rows
        if current and (full or wider * (len(current) + 1) > budget):
            out.append(current)
            current, wider = [], len(row)
        current.append(index)
        width = wider
    if current:
        out.append(current)
    return out


def padded(rows: list, device) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """`(ids, attention mask, targets)` of right-padded rows; a target is the next token, -100 where there is none."""
    width = max(len(row) for row in rows)
    ids = torch.zeros(len(rows), width, dtype=torch.long)
    mask = torch.zeros(len(rows), width, dtype=torch.long)
    for number, row in enumerate(rows):
        ids[number, :len(row)] = torch.tensor(row)
        mask[number, :len(row)] = 1
    targets = torch.full_like(ids, -100)
    targets[:, :-1] = torch.where(mask[:, 1:].bool(), ids[:, 1:], -100)
    return ids.to(device), mask.to(device), targets.to(device)


def gradients(model, tokenizer, texts, max_length: int, names: list[str], budget: int | None = None) -> dict:
    """The summed next-token loss gradient of every named linear weight over the texts, divided by the tokens.

    Rows are padded on the right into batches of at most `budget` positions (default `batch_tokens`); with the
    attention mask and causal attention a row's tokens see only their own row, so a batch gives the sum of the rows'
    gradients.
    """
    layers = statistics.linear_layers(model)
    flags = {n: layers[n].weight.requires_grad for n in names}
    for parameter in model.parameters():
        parameter.requires_grad_(False)
    for n in names:
        layers[n].weight.requires_grad_(True)
        layers[n].weight.grad = None
    device = next(model.parameters()).device
    rows = token_rows(tokenizer, texts, max_length)
    tokens = sum(len(row) - 1 for row in rows)
    was = model.training
    model.eval()
    try:
        for group in batches(rows, budget or batch_tokens(model, max_length)):
            ids, mask, targets = padded([rows[i] for i in group], device)
            logits = model(input_ids=ids, attention_mask=mask).logits.float()
            loss = torch.nn.functional.cross_entropy(logits.reshape(-1, logits.shape[-1]), targets.reshape(-1),
                                                     ignore_index=-100, reduction="sum")
            loss.backward()
        return {n: layers[n].weight.grad.float() / max(tokens, 1) for n in names if layers[n].weight.grad is not None}
    finally:
        for n in names:
            layers[n].weight.grad = None
            layers[n].weight.requires_grad_(flags[n])
        model.train(was)


def direction(g: torch.Tensor, sigma: Factor, gram: Factor, damping: float) -> torch.Tensor:
    """The cheapest descent direction for the gradient under the price: (G + δ)⁻¹ g (Σ + δ)⁻¹, scale-free damping."""
    strength = 1.0 / damping
    left = gram.solve(g, strength)
    return sigma.solve(left.T, strength).T


def score(g_fit: torch.Tensor, g_test: torch.Tensor, sigma: Factor, gram: Factor, damping: float) -> float:
    """Cross-fitted efficiency: the loss decrease on the other half that a step bought, squared, per predicted KL.

    A direction fitted on one half that does not lower the loss on the other half scores 0.
    """
    from .factors import cost
    step = direction(g_fit, sigma, gram, damping)
    gain = float((g_test.float() * step).sum())
    price = cost(step, sigma, gram)
    return gain * gain / price if gain > 0 and price > 0 else 0.0


def placement(model, tokenizer, factors: dict, texts: list[str], share: float, *, max_length: int = 512,
              damping: float = 0.01, log=print) -> tuple[list[str], dict]:
    """M1: the names of the linear layers to train, the best `share` by cross-fitted cost, and every score."""
    names = [n for n in statistics.linear_layers(model) if n in factors]
    if len(texts) < 2:
        raise ValueError("placement needs at least two rows of training text")
    half = len(texts) // 2
    first = gradients(model, tokenizer, texts[:half], max_length, names)
    second = gradients(model, tokenizer, texts[half:], max_length, names)
    scores = {}
    for n in names:
        if n in first and n in second:
            f = factors[n]
            a = score(first[n], second[n], f["in"], f["out"], damping)
            b = score(second[n], first[n], f["in"], f["out"], damping)
            scores[n] = 0.5 * (a + b)
    ranked = sorted(scores, key=lambda n: (-scores[n], n))
    count = max(1, math.ceil(share * len(ranked)))
    chosen = sorted(ranked[:count])
    log(f"lotse placement: {count} of {len(ranked)} layers, best {ranked[0] if ranked else '-'}")
    return chosen, scores


def random_placement(model, factors: dict, share: float, seed: int, log=print) -> tuple[list[str], dict]:
    """M1's control: as many linear layers as `placement` would choose for `share`, drawn at random with `seed`."""
    import random
    names = sorted(n for n in statistics.linear_layers(model) if n in factors)
    count = max(1, math.ceil(share * len(names)))
    chosen = sorted(random.Random(seed).sample(names, count))
    log(f"lotse placement: {count} of {len(names)} layers at random (seed {seed})")
    return chosen, {}


def idf_table(tokenizer, texts: list[str], vocabulary: int, batch: int = 1024) -> torch.Tensor:
    """M10: idf(t) = ln((N + 1) / (df(t) + 1)) + 1 over the rows as documents, for every token id below `vocabulary`.

    The rows are tokenized `batch` at a time; df counts each (row, token) pair once.
    """
    counts = torch.zeros(vocabulary, dtype=torch.long)
    for start in range(0, len(texts), batch):
        encoded = tokenizer(list(texts[start:start + batch]), add_special_tokens=False)["input_ids"]
        lengths = torch.tensor([len(ids) for ids in encoded], dtype=torch.long)
        flat = torch.tensor([i for ids in encoded for i in ids], dtype=torch.long)
        row = torch.repeat_interleave(torch.arange(len(encoded)), lengths)
        keep = (flat >= 0) & (flat < vocabulary)
        pairs = torch.unique(row[keep] * vocabulary + flat[keep])
        counts += torch.bincount(pairs % vocabulary, minlength=vocabulary)
    return (torch.log((len(texts) + 1) / (counts.double() + 1)) + 1).float()


def write_idf(path: str, tokenizer, dataset_paths: list[str], vocabulary: int) -> int:
    texts = data.read_rows(dataset_paths)
    if not texts:
        raise ValueError("the information-weighted loss needs local training datasets with text")
    tmp = f"{path}.tmp"
    torch.save(idf_table(tokenizer, texts, vocabulary), tmp)
    os.replace(tmp, path)
    return len(texts)
