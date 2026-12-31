"""M9 masked-input: a second next-token loss on a copy of the batch with randomly masked inputs."""

import os

import torch

from ..runtime import Module, is_main, unwrap

ID = "masked-input"
SEED = 0


def mask_inputs(input_ids, rate_min: float, rate_max: float, mask_id: int, generator, *, eligible=None,
                position_ids=None):
    """The input ids with every eligible position replaced by `mask_id` with probability r, and the mask.

    r ~ U(rate_min, rate_max) is drawn once per sequence (arXiv 2606.06888, Sec. 3.2). A row that packs several
    sequences (padding-free training) is split at its position ids that restart at 0, so each packed sequence draws its
    own r. `eligible` (bool, the shape of the ids) limits masking to real tokens, e.g. the attention mask.

    Everything runs on the device of the ids, with `generator` on that device: a row has at most `width` sequences,
    so the rates are drawn for `width + 1` segments and nothing is read back.
    """
    rows, width = input_ids.shape
    device = input_ids.device
    if position_ids is not None and position_ids.shape == input_ids.shape:
        segment = torch.cumsum((position_ids.to(device) == 0).long(), dim=-1)
    else:
        segment = torch.zeros(rows, width, dtype=torch.long, device=device)
    rates = rate_min + (rate_max - rate_min) * torch.rand(rows, width + 1, generator=generator, device=device)
    rate = torch.gather(rates, 1, segment)
    masked = torch.rand(rows, width, generator=generator, device=device) < rate
    if eligible is not None:
        masked &= eligible.to(input_ids.device).bool()
    return torch.where(masked, torch.full_like(input_ids, mask_id), input_ids), masked


def next_token_loss(outputs, labels, num_items_in_batch=None, loss_scale=None, run=None):
    """MS-SWIFT's cross-entropy, summed and divided by the supervised tokens; through `lotse.lean` without the full
    logits when lean-loss is chosen (then the token accuracy goes to `run`)."""
    from .. import lean
    token_loss = lean.per_token_loss(outputs, labels, run)
    return lean.mean_loss(token_loss, labels, num_items_in_batch, loss_scale)


class Runtime(Module):
    """L = L_NTP(x) + λ · L_NTP(x̃), x̃ the batch with every token replaced by a mask token with probability
    r ~ U(r_min, r_max) per sequence (Masked-Input Regularization, arXiv 2606.06888, Sec. 3.2 and App. A.7; defaults
    r_min 0, r_max 0.5, λ 0.4 from App. A.7).

    The masked pass predicts the original next tokens at every supervised position (the paper writes L_NTP(x̃) and
    does not name the targets; predicting the mask token itself would be meaningless). Deviations:
    - Mask token: the paper adds a new [MASK] token to the tokenizer. A loss module cannot grow the vocabulary, so
      Lotse uses the tokenizer's mask token if it has one, else its padding token, else its end-of-text token
      (Qwen3: <|endoftext|>), which the model already knows as a separator.
    - The paper pre-trains from scratch on 100M-token corpora for many epochs; continued pre-training is Lotse's
      transfer. Evaluation uses plain cross-entropy.
    The loss sees only the outputs and labels, so `on_train_begin` hooks the model's forward to keep the inputs of
    the batch (input ids, attention mask, position ids) for the second, masked forward pass.
    """

    def __init__(self, run, settings):
        super().__init__(run, settings)
        if settings["rate_min"] > settings["rate_max"]:
            raise ValueError("masked-input: rate_min must not exceed rate_max")
        self.model, self.inputs, self.handle, self.inside = None, None, None, False
        self.generators = {}  # one per device, seeded alike
        self.mask_id = None

    def on_train_begin(self, trainer, model):
        if self.handle is not None:
            return
        self.model = unwrap(model)
        self.handle = self.model.register_forward_pre_hook(self._keep_inputs, with_kwargs=True)
        self.mask_id = mask_token(trainer.template.tokenizer)
        if is_main():
            print(f"lotse masked input: mask token {self.mask_id}, rate U({self.settings['rate_min']}, "
                  f"{self.settings['rate_max']}), weight {self.settings['weight']}")

    def generator(self, device) -> torch.Generator:
        if device not in self.generators:
            self.generators[device] = torch.Generator(device=device).manual_seed(SEED + 1000003 * _rank())
        return self.generators[device]

    def _keep_inputs(self, _module, args, kwargs):
        if not self.inside:
            self.inputs = (args, dict(kwargs))

    def on_train_end(self, trainer, model, state):
        if self.handle is not None:
            self.handle.remove()
            self.handle, self.inputs = None, None

    def masked_outputs(self):
        """The model's outputs on the masked copy of the last batch it saw."""
        args, kwargs = self.inputs
        if args:
            kwargs = {"input_ids": args[0], **kwargs}
            args = args[1:]
        ids = kwargs.get("input_ids")
        if ids is None:
            raise RuntimeError("the masked-input loss needs the batch's input ids; this run passes embeddings")
        attention = kwargs.get("attention_mask")
        eligible = attention.bool() if attention is not None and attention.shape == ids.shape else None
        masked, _where = mask_inputs(ids, self.settings["rate_min"], self.settings["rate_max"], self.mask_id,
                                     self.generator(ids.device), eligible=eligible,
                                     position_ids=kwargs.get("position_ids"))
        self.inside = True
        try:
            return self.model(*args, **{**kwargs, "input_ids": masked})
        finally:
            self.inside = False

    def loss(self, trainer, outputs, labels, num_items_in_batch=None, loss_scale=None):
        clean = next_token_loss(outputs, labels, num_items_in_batch, loss_scale, self.run)
        weight = self.settings["weight"]
        if not trainer.model.training or weight == 0 or self.inputs is None:
            return clean
        masked = next_token_loss(self.masked_outputs(), labels, num_items_in_batch, loss_scale)
        self.inputs = None
        self.run.metric("masked_loss", masked.detach())
        return clean + weight * masked.to(clean.device)


def mask_token(tokenizer) -> int:
    """The id the masked positions get: the tokenizer's mask, padding or end-of-text token, the first it has."""
    for name in ("mask_token_id", "pad_token_id", "eos_token_id"):
        value = getattr(tokenizer, name, None)
        if value is not None:
            return int(value)
    raise RuntimeError("the masked-input loss needs a mask, padding or end-of-text token in the tokenizer")


def _rank() -> int:
    return int(os.environ.get("RANK", "0"))
