"""What the modules share inside the MS-SWIFT trainer: the run, the base of their `Runtime` and the model helpers.

A `Run` is built in every training process from the resolved plan that the launcher wrote (LOTSE_RUN). Each module's
`Runtime` (in `lotse.modules`) has the hooks it needs; the bridge in `swift_bridge` calls them. A module never
changes what it does not own: the optimizer's groups, the weights it protects, or the loss it weights.
"""

import json
import math
import os

import torch

from . import statistics

PLAN_ENV = "LOTSE_RUN"


# ---------------------------------------------------------------- helpers

def lora_layers(model) -> dict:
    """`{canonical name: (A weight r×in, B weight out×r, scale)}` of the active LoRA adapter of every adapted layer."""
    found = {}
    for name, module in model.named_modules():
        if hasattr(module, "lora_A") and hasattr(module, "scaling") and isinstance(module.lora_A, torch.nn.ModuleDict):
            for adapter in getattr(module, "active_adapters", None) or list(module.lora_A.keys()):
                if adapter in module.lora_A:
                    found[statistics.canonical(name)] = (module.lora_A[adapter].weight, module.lora_B[adapter].weight,
                                                         float(module.scaling[adapter]))
                    break
    return found


def trained_linears(model) -> dict:
    """`{canonical name: weight}` of the linear layers whose own weight trains (full training)."""
    return {name: layer.weight for name, layer in statistics.linear_layers(model).items() if layer.weight.requires_grad}


def unwrap(model):
    """The model inside the wrappers of accelerate and DDP."""
    while hasattr(model, "module") and isinstance(model.module, torch.nn.Module):
        model = model.module
    return model


def is_main() -> bool:
    return int(os.environ.get("RANK", "0")) == 0


# ---------------------------------------------------------------- the run

class Run:
    """The resolved plan of one training run and the modules that act in this process."""

    def __init__(self, plan: dict):
        self.plan = plan
        self._factors = None
        self.trainer = None
        self._pending = {}  # name: (sum, count) of tensor metrics, on their device
        self.state = {}  # values that modules share during the run, e.g. the monitor's last measured KL (a tensor)
        self.stop_reason = None
        from . import modules
        self.modules = [code.Runtime(self, settings) for _id, code, settings in modules.active(plan)
                        if hasattr(code, "Runtime")]

    @staticmethod
    def from_environment() -> "Run | None":
        path = os.environ.get(PLAN_ENV)
        if not path:
            return None
        with open(path, encoding="utf-8") as stream:
            return Run(json.load(stream))

    def factors(self, device) -> dict:
        """The reference statistics on `device`, loaded once."""
        if self._factors is None:
            path = self.plan.get("statistics_file")
            if not path:
                raise RuntimeError("this run has no reference statistics, but a module needs them")
            self._factors, _ = statistics.load(path, device)
        return self._factors

    def request_stop(self, reason: str):
        """Ends the training after this step, with a checkpoint: the bridge sets the trainer's stop and save flags."""
        if self.stop_reason is None:
            self.stop_reason = reason
            print(f"lotse: {reason}", flush=True)

    def hooks(self, name: str) -> list:
        return [m for m in self.modules if hasattr(m, name)]

    def metric(self, name: str, value):
        """Report a value in the training log as `lotse_<name>`, averaged since the last log line; values that are not
        finite are left out. A tensor stays on its device until `flush_metrics`, so a module that reports every step
        costs no host sync per step."""
        if self.trainer is None:
            return
        if isinstance(value, torch.Tensor):
            value = value.detach().float().reshape(())
            finite = torch.isfinite(value)
            total, count = self._pending.get(name, (0.0, 0.0))
            self._pending[name] = (total + torch.where(finite, value, 0.0), count + finite.float())
        elif math.isfinite(value):
            self.trainer.custom_metrics["train"][f"lotse_{name}"].update(float(value))

    def flush_metrics(self):
        """Hand the tensor values reported since the last log line to the trainer, as their means: the callback calls
        it on the steps where the trainer logs."""
        pending, self._pending = self._pending, {}
        if self.trainer is None:
            return
        for name, (total, count) in pending.items():
            count = float(count)
            if count:
                self.trainer.custom_metrics["train"][f"lotse_{name}"].update(float(total) / count)


class Module:
    """The base of a module's `Runtime`: its run and its resolved settings."""

    def __init__(self, run: Run, settings: dict):
        self.run, self.settings = run, settings
