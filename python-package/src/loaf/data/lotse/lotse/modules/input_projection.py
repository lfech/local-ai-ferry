"""M3 input-projection: updates orthogonal to the main input directions of general text."""

import torch

from ..runtime import Module, lora_layers, trained_linears, unwrap

ID = "input-projection"


class Runtime(Module):
    """Keeps every update orthogonal to the main input directions Q of general text (arXiv 2606.31092, 2612.02912).

    LoRA: ΔW = s·B·A, so A ← A (I − Q Qᵀ) gives ΔW Q = 0. Full training: the update of the step is projected,
    W ← W − (W − W_before) Q Qᵀ, which keeps the change orthogonal whatever the optimizer did.
    """

    def setup_optimizer(self, model, optimizer):
        model = unwrap(model)
        weight = next(model.parameters())
        factors = self.run.factors(weight.device)
        self.targets = []  # (weight, Q, keep a copy before the step)
        adapters = lora_layers(model)
        if adapters:
            for name, (a, _b, _s) in adapters.items():
                if name in factors:
                    q = factors[name]["in"].directions(self.settings["energy"], self.settings["max_directions"])
                    if q.shape[1]:
                        self.targets.append((a, q.to(a.device, torch.float32), False))
        else:
            for name, w in trained_linears(model).items():
                if name in factors:
                    q = factors[name]["in"].directions(self.settings["energy"], self.settings["max_directions"])
                    if q.shape[1]:
                        self.targets.append((w, q.to(w.device, torch.float32), True))
        self.copies = []
        # LoRA factors of one shape are projected together: one batched product per shape instead of one per layer.
        # Q is padded with zero columns to the most directions in the group, which leaves the projection unchanged.
        groups = {}
        for weight, q, full in self.targets:
            if not full:
                groups.setdefault((tuple(weight.shape), weight.device), []).append((weight, q))
        self.groups = []
        for members in groups.values():
            width = max(q.shape[1] for _w, q in members)
            stacked = torch.zeros(len(members), members[0][1].shape[0], width, device=members[0][0].device)
            for i, (_w, q) in enumerate(members):
                stacked[i, :, :q.shape[1]] = q
            self.groups.append(([w for w, _q in members], stacked))
        self.project_lora()
        count = [q.shape[1] for _w, q, _c in self.targets]
        if count:
            self.run.metric("protected_directions", sum(count) / len(count))

    @torch.no_grad()
    def project_lora(self):
        for weights, q in self.groups:
            a = torch.stack([w.float() for w in weights])  # layers × r × in
            a = a - (a @ q) @ q.transpose(1, 2)
            torch._foreach_copy_(weights, list(a.unbind(0)))

    @torch.no_grad()
    def before_step(self):
        self.copies = [w.detach().clone() if full else None for w, _q, full in self.targets]

    @torch.no_grad()
    def after_step(self):
        for (weight, q, full), before in zip(self.targets, self.copies):
            if full:
                change = (weight - before).float()
                weight.sub_(((change @ q) @ q.T).to(weight.dtype))
        self.copies = []
        self.project_lora()
