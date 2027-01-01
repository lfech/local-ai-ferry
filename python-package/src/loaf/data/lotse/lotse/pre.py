"""Measurements before MS-SWIFT starts: the batched next-token gradients of linear layers, which M11's adapter start
reads."""

import torch

from . import statistics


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
