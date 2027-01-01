"""M17 terminal-averaging: a blend of the last weights and the mean of the last snapshots."""

import torch

from ..runtime import Module, is_main, unwrap

ID = "terminal-averaging"


class Runtime(Module):
    """Returns (1 − blend)·θ_T + blend·(1/K)·Σ_{j<K} θ_{T−j·s} (arXiv 2609.25482), θ_T included, s = spacing·T.

    The running sum holds only the trained parameters in float32: on their own device when it takes at most a tenth
    of the free GPU memory (a LoRA adapter), else on the CPU (full training). At the end the blend is written into the
    final checkpoint; its raw weights are kept in `lotse-raw/`.
    """

    def on_train_begin(self, trainer, model):
        total = max(1, int(trainer.state.max_steps))
        spacing = max(1, round(self.settings["spacing"] * total))
        self.steps = {total - j * spacing for j in range(self.settings["snapshots"]) if total - j * spacing >= 1}
        self.sum, self.taken = None, 0
        trained = [p for p in unwrap(model).parameters() if p.requires_grad]
        size = sum(4 * p.numel() for p in trained)
        on_gpu = bool(trained) and trained[0].is_cuda and size <= 0.1 * torch.cuda.mem_get_info(trained[0].device)[0]
        self.device = trained[0].device if on_gpu else torch.device("cpu")

    @torch.no_grad()
    def on_step_end(self, trainer, model, state):
        if state.global_step not in self.steps:
            return
        params = {n: p.detach() for n, p in unwrap(model).named_parameters() if p.requires_grad}
        if self.sum is None:
            # A new float32 tensor: .float() alone would return a float32 parameter itself.
            self.sum = {n: p.to(self.device, torch.float32, copy=True) for n, p in params.items()}
        else:
            for name, value in params.items():
                self.sum[name] += value.to(self.device, torch.float32)
        self.taken += 1

    @torch.no_grad()
    def on_train_end(self, trainer, model, state):
        if not self.taken:
            return
        model = unwrap(model)
        blend = self.settings["blend"]
        for name, p in model.named_parameters():
            if name in self.sum:
                mean = (self.sum[name] / self.taken).to(p.device)
                p.copy_(((1 - blend) * p.float() + blend * mean).to(p.dtype))
        self.run.metric("averaged_snapshots", self.taken)
        from .. import checkpoints
        folder = checkpoints.final(trainer.args.output_dir)
        if folder and is_main():
            checkpoints.keep_raw(folder)
            trainer.save_model(folder)
            checkpoints.record(folder, "terminal-averaging", {**self.settings, "snapshots_taken": self.taken})
