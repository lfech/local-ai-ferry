"""The causal-LM cross-entropy without the positions × vocabulary logits (the idea of Cut Cross-Entropy, arXiv
2411.09009, and Liger's fused linear cross-entropy), in plain PyTorch.

While the model trains, the output head returns its input, the final hidden states, instead of the logits. The
loss multiplies them with the head's weight a chunk of positions at a time, each chunk under activation
checkpointing, so neither the forward nor the backward pass holds more than one chunk of logits; the backward pass
recomputes each chunk. The numbers are MS-SWIFT's: the same per-token cross-entropy in the same layout
(`per_token_loss_func`), logits computed in the head's dtype and then in fp32, as MS-SWIFT does.

The head keeps its normal forward pass outside training (evaluation, prediction, generation) and whenever gradients
are off (`torch.no_grad`, as in a module's extra evaluations), so only the training loss sees hidden states.
"""

import types

import torch
from torch.nn import functional as F
from torch.utils.checkpoint import checkpoint

CPU_BUDGET = 1 << 28  # bytes for the logits of one chunk and their gradient on the CPU
GPU_BUDGET = 1 << 30  # at most this on a GPU, and an eighth of the free memory

_HEAD = None  # the head bypassed in this process, as a `Head`


class Head:
    """The output head of a model, bypassed while it trains with gradients on."""

    def __init__(self, model, chunk: int):
        head = model.get_output_embeddings()
        if not isinstance(head, torch.nn.Linear) or hasattr(head, "lora_A") or hasattr(head, "base_layer"):
            raise RuntimeError("lean-loss needs a plain linear output head; this one is wrapped "
                               f"({type(head).__name__}): do not train lm_head with an adapter")
        config = getattr(model, "config", None)
        if getattr(config, "final_logit_softcapping", None):
            raise RuntimeError("lean-loss does not apply logit soft-capping; this model uses it")
        if head.weight.numel() == 0:
            raise RuntimeError("lean-loss needs the whole head weight on this process (no ZeRO-3 partitioning)")
        self.head, self.chunk = head, chunk or default_chunk(head.weight)
        self.normal = head.forward

        def forward(module, hidden):
            if module.training and torch.is_grad_enabled():
                return hidden
            return self.normal(hidden)

        head.forward = types.MethodType(forward, head)

    def remove(self):
        if "forward" in vars(self.head):
            del self.head.forward

    def bypassed(self, logits: torch.Tensor) -> bool:
        """Whether `logits` are the hidden states the bypassed head returned."""
        weight = self.head.weight
        return logits.shape[-1] == weight.shape[1] and weight.shape[0] != weight.shape[1]


def install(model, chunk: int = 0) -> Head:
    """Bypass the output head of `model` while it trains; `chunk` positions per chunk, 0 chooses from memory."""
    global _HEAD
    remove()
    _HEAD = Head(model, chunk)
    return _HEAD


def remove():
    global _HEAD
    if _HEAD is not None:
        _HEAD.remove()
        _HEAD = None


def active() -> Head | None:
    return _HEAD


def default_chunk(weight: torch.Tensor) -> int:
    """Positions per chunk such that a chunk's fp32 logits, their softmax gradient and the head-dtype logits fit
    the budget: on a GPU an eighth of the free memory, at most GPU_BUDGET; CPU_BUDGET on the CPU."""
    budget = CPU_BUDGET
    if weight.device.type == "cuda":
        free, _total = torch.cuda.mem_get_info(weight.device)
        budget = min(GPU_BUDGET, free // 8)
    per_position = weight.shape[0] * (4 + 4 + weight.element_size())
    return max(1, budget // per_position)


def _chunk_loss(hidden, weight, bias, targets):
    # The head's input in the head's dtype: a bf16 model may hand over float32 hidden states (seen with gradient
    # checkpointing off, triage L0), which the real head would have received under its own dtype.
    logits = F.linear(hidden.to(weight.dtype), weight, bias).float()
    return F.cross_entropy(logits, targets, ignore_index=-100, reduction="none"), logits.detach().argmax(-1)


def chunked_token_loss(hidden: torch.Tensor, weight: torch.Tensor, bias, labels: torch.Tensor,
                       chunk: int) -> tuple[torch.Tensor, torch.Tensor]:
    """`(per-token loss, predicted ids)`, both flat over rows × positions as MS-SWIFT's `per_token_loss_func`: the
    loss at position t is the cross-entropy of the next token labels[t + 1], 0 where it is -100."""
    width = hidden.shape[-1]
    flat = hidden.reshape(-1, width)
    targets = torch.roll(labels, shifts=-1, dims=-1).reshape(-1).to(flat.device)
    losses, predictions = [], []
    for start in range(0, flat.shape[0], chunk):
        part = slice(start, start + chunk)
        loss, predicted = checkpoint(_chunk_loss, flat[part], weight, bias, targets[part], use_reentrant=False)
        losses.append(loss)
        predictions.append(predicted)
    return torch.cat(losses), torch.cat(predictions)


def per_token_loss(outputs, labels: torch.Tensor, run=None) -> torch.Tensor:
    """MS-SWIFT's per-token loss of `outputs`: from the hidden states in chunks when the head was bypassed, else
    `lotse.api.per_token_loss`, the same as MS-SWIFT's `per_token_loss_func` on every backend.

    In the chunked case `outputs.logits` is set to None, so that MS-SWIFT does not take an accuracy of hidden
    states; the token accuracy (next-token argmax against labels != -100, MS-SWIFT's `token` strategy) is reported
    to `run` as `token_acc` instead, when a run is given.
    """
    head = active()
    logits = outputs.logits
    if head is None or logits is None or not head.bypassed(logits):
        from .api import per_token_loss as full_logits_loss
        return full_logits_loss(outputs, labels)
    weight = head.head.weight
    loss, predicted = chunked_token_loss(logits, weight, head.head.bias, labels, head.chunk)
    outputs.logits = None
    if run is not None:
        targets = torch.roll(labels, shifts=-1, dims=-1).reshape(-1).to(predicted.device)
        valid = targets != -100
        run.metric("token_acc", ((predicted == targets) & valid).sum() / valid.sum().clamp_min(1))
    return loss


def mean_loss(token_loss, labels, num_items_in_batch=None, loss_scale=None) -> torch.Tensor:
    """MS-SWIFT's default reduction: the per-token loss times loss_scale (which MS-SWIFT hands over already shifted
    and flat), summed, divided by the supervised tokens (`num_items_in_batch`, else labels[:, 1:] != -100)."""
    if loss_scale is not None:
        token_loss = token_loss * loss_scale
    if num_items_in_batch is None:
        num_items_in_batch = (labels[:, 1:] != -100).sum()
    return token_loss.sum() / num_items_in_batch
