"""M7 monitor: predicted and measured side effects while the run trains."""

import torch

from ..runtime import Module, lora_layers, trained_linears, unwrap

ID = "monitor"
# Tokens per forward pass while the run trains: the training holds the GPU too, and the float32 log-probabilities of
# 1024 tokens over Qwen3's vocabulary take 0.6 GB each.
TOKENS = 1024


class Runtime(Module):
    """Logs `lotse_predicted_kl` (½ tr(G ΔW Σ ΔWᵀ) summed over the layers) and `lotse_kl` (measured KL divergence
    to the start model on reference text) every `every` steps."""

    def on_train_begin(self, trainer, model):
        model = unwrap(model)
        self.every = self.settings["every"] or max(1, int(trainer.args.logging_steps))
        device = next(model.parameters()).device
        self.factors = self.run.factors(device)
        self.adapters = lora_layers(model)
        self.start = {}
        if not self.adapters:
            self.start = {n: w.detach().clone() for n, w in trained_linears(model).items() if n in self.factors}
        self.chunks, self.reference = self._reference(trainer), None
        if not self.adapters and self.chunks is not None:
            self.reference = self._log_probs(model)  # the start model's answers, kept on the CPU

    def _reference(self, trainer):
        from .. import data
        path = self.run.plan["reference"]["dataset"]
        if not path:
            return None
        texts = data.read_reference(path, "test", limit=2000, seed=1)
        tokenizer = trainer.template.tokenizer
        chunks = data.chunks(tokenizer, texts, 256, self.settings["kl_tokens"])
        return torch.tensor([c for c in chunks if len(c) == 256]) if chunks else None

    @torch.no_grad()
    def _log_probs(self, model):
        from ..evaluate import log_probs
        device = next(model.parameters()).device
        was = model.training
        model.eval()
        try:
            step = max(1, TOKENS // self.chunks.shape[1])
            return torch.cat([log_probs(model, self.chunks[i:i + step].to(device)).half().cpu()
                              for i in range(0, len(self.chunks), step)])
        finally:
            model.train(was)

    @torch.no_grad()
    def measured_kl(self, model):
        """KL(start ‖ now) per token on the reference chunks, in batches, as a tensor on the device."""
        if self.chunks is None or not len(self.chunks):
            return None
        from ..evaluate import log_probs
        was = model.training
        model.eval()
        device = next(model.parameters()).device
        total = torch.zeros((), device=device)
        step = max(1, TOKENS // self.chunks.shape[1])
        try:
            for i in range(0, len(self.chunks), step):
                ids = self.chunks[i:i + step].to(device)
                now = log_probs(model, ids)
                if self.adapters:
                    with model.disable_adapter():
                        start = log_probs(model, ids)
                else:
                    start = self.reference[i:i + step].to(device).float()
                total += torch.nn.functional.kl_div(now, start, reduction="sum", log_target=True)
                del now, start
        finally:
            model.train(was)
        return total / self.chunks.numel()

    @torch.no_grad()
    def predicted_kl(self, model):
        """The summed price of the change so far, as a tensor on the device."""
        from ..factors import lora_price, price
        total = 0.0
        if self.adapters:
            for name, (a, b, scale) in self.adapters.items():
                if name in self.factors:
                    total = total + lora_price(b, a, scale, self.factors[name]["in"], self.factors[name]["out"])
        else:
            for name, w in trained_linears(model).items():
                if name in self.start:
                    total = total + price(w - self.start[name], self.factors[name]["in"], self.factors[name]["out"])
        return total if isinstance(total, torch.Tensor) else torch.zeros(())

    def on_step_end(self, trainer, model, state):
        if state.global_step % self.every:
            return
        model = unwrap(model)
        self.run.metric("predicted_kl", self.predicted_kl(model))
        measured = self.measured_kl(model)
        if measured is not None:
            self.run.metric("kl", measured)
            self.run.state["kl"] = measured
