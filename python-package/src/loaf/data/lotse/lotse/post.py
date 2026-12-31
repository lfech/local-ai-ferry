"""Steps on finished checkpoints: M5 Fisher pull-back and M4 grafting. They read and write safetensors files only.

An adapter checkpoint holds `…<layer>.lora_A.weight` (r × in) and `…<layer>.lora_B.weight` (out × r); its scale is
lora_alpha / r (rsLoRA: / √r). A full checkpoint holds `<layer>.weight`; its change is measured against the start model.
"""

import json
import math
import os
import shutil

import torch
from safetensors import safe_open
from safetensors.torch import load_file, save_file

from . import checkpoints, devices


# ---------------------------------------------------------------- reading checkpoints

class Weights:
    """Lazy access to the tensors of a model folder, sharded or not."""

    def __init__(self, folder: str):
        self.folder = folder
        index = os.path.join(folder, "model.safetensors.index.json")
        if os.path.isfile(index):
            with open(index, encoding="utf-8") as stream:
                self.where = json.load(stream)["weight_map"]
        else:
            self.where = {}
            for name in checkpoints.weight_files(folder):
                if name.endswith(".safetensors"):
                    with safe_open(os.path.join(folder, name), "pt") as handle:
                        self.where.update({key: name for key in handle.keys()})
        self.handles = {}

    def __contains__(self, key):
        return key in self.where

    def get(self, key: str) -> torch.Tensor:
        name = self.where[key]
        if name not in self.handles:
            self.handles[name] = safe_open(os.path.join(self.folder, name), "pt")
        return self.handles[name].get_tensor(key)

    def numel(self, key: str) -> int:
        """The size of a tensor, read from the file's header only."""
        name = self.where[key]
        if name not in self.handles:
            self.handles[name] = safe_open(os.path.join(self.folder, name), "pt")
        return math.prod(self.handles[name].get_slice(key).get_shape())

    def files(self) -> dict[str, list[str]]:
        out = {}
        for key, name in self.where.items():
            out.setdefault(name, []).append(key)
        return out


def adapter_scales(folder: str, keys) -> dict[str, float]:
    """The scale of every adapted layer (canonical name) of an adapter checkpoint."""
    with open(os.path.join(folder, "adapter_config.json"), encoding="utf-8") as stream:
        config = json.load(stream)
    alpha, rank = config.get("lora_alpha", 8), config.get("r", 8)
    alphas, ranks = config.get("alpha_pattern") or {}, config.get("rank_pattern") or {}
    scales = {}
    for key in keys:
        if key.endswith(".lora_A.weight"):
            name = layer_name(key)
            r = next((v for k, v in ranks.items() if name.endswith(k)), rank)
            a = next((v for k, v in alphas.items() if name.endswith(k)), alpha)
            scales[name] = a / (math.sqrt(r) if config.get("use_rslora") else r)
    return scales


def layer_name(key: str) -> str:
    """The canonical layer name of a checkpoint key."""
    for prefix in ("base_model.model.",):
        if key.startswith(prefix):
            key = key[len(prefix):]
    for suffix in (".lora_A.weight", ".lora_B.weight", ".base_layer.weight", ".weight"):
        if key.endswith(suffix):
            return key[: -len(suffix)]
    return key


def adapter_pairs(tensors: dict) -> dict[str, tuple[str, str]]:
    """`{layer: (key of A, key of B)}` of an adapter's tensors."""
    pairs = {}
    for key in tensors:
        if key.endswith(".lora_A.weight"):
            partner = key[: -len(".lora_A.weight")] + ".lora_B.weight"
            if partner in tensors:
                pairs[layer_name(key)] = (key, partner)
    return pairs


# ---------------------------------------------------------------- M5 Fisher pull-back

def bisect(ratio, keep: float, low: float = 1e-12, high: float = 1e12, steps: int = 80) -> float:
    """The strength c at which `ratio(c)` (falling from 1 to 0) equals `keep`, on a logarithmic scale."""
    if keep >= 1:
        return 0.0
    lo, hi = math.log(low), math.log(high)
    for _ in range(steps):
        mid = (lo + hi) / 2
        if ratio(math.exp(mid)) > keep:
            lo = mid
        else:
            hi = mid
    return math.exp((lo + hi) / 2)


def pullback_adapter(folder: str, factors: dict, keep: float, device: str | None = None) -> dict:
    """Kronecker product form on an adapter: B ← (I + a G)⁻¹ B, A ← A (I + a Σ)⁻¹ with a = √c, c chosen so that the
    Frobenius norm of the whole change keeps the share `keep`. Rank and layout of the adapter stay.

    Runs on the GPU when there is one (`device` None): the bisection solves every layer some 80 times."""
    raw = checkpoints.raw_folder(folder)
    name = "adapter_model.safetensors"
    tensors = load_file(os.path.join(raw, name))
    scales = adapter_scales(raw, tensors)
    pairs = {n: keys for n, keys in adapter_pairs(tensors).items() if n in factors}
    if not pairs:
        raise ValueError("fisher-pullback: no adapted layer of this checkpoint has reference statistics")
    if device is None:
        used = {n: factors[n] for n in pairs}
        size = devices.factor_bytes(used) + sum(4 * (tensors[a].numel() + tensors[b].numel()) for a, b in pairs.values())
        device = devices.math_device(2 * size)
    work = {n: (tensors[a].to(device).float(), tensors[b].to(device).float(),
                {side: f.to(device) for side, f in factors[n].items()}) for n, (a, b) in pairs.items()}

    def norm2(b, a):
        return ((b.T @ b) * (a @ a.T)).sum()

    def pulled(c):
        root = math.sqrt(c)
        return {n: (f["out"].solve(b, root, normalized=False), f["in"].solve(a.T, root, normalized=False).T)
                for n, (a, b, f) in work.items()}

    def total(changes):
        # One sum on the device, one transfer per evaluation.
        return float(sum(scales[n] ** 2 * norm2(b, a) for n, (b, a) in changes))

    before = total((n, (b, a)) for n, (a, b, _f) in work.items())

    def ratio(c):
        return math.sqrt(total(pulled(c).items()) / before)

    strength = bisect(ratio, keep)
    for n, (b, a) in pulled(strength).items():
        key_a, key_b = pairs[n]
        tensors[key_a] = a.to(tensors[key_a].dtype).cpu().contiguous()
        tensors[key_b] = b.to(tensors[key_b].dtype).cpu().contiguous()
    checkpoints.keep_raw(folder)
    save_file(tensors, os.path.join(folder, name), metadata={"format": "pt"})
    return {"form": "kronecker", "strength": strength, "layers": len(pairs), "kept": ratio(strength), "device": device}


def pullback_full(folder: str, start_folder: str, factors: dict, keep: float, form: str = "diagonal",
                  device: str | None = None) -> dict:
    """On full weights: W ← W0 + ΔW / (1 + c·g_i·s_j) (diagonal, as in 2612.44069 with the K-FAC diagonal), or
    W0 + (I + √c G)⁻¹ ΔW (I + √c Σ)⁻¹ (kronecker); c chosen so that the change keeps the share `keep` of its norm.

    Runs on the GPU when the changes, their diagonals and the statistics fit into half its free memory (`device`
    None), else on the CPU."""
    raw = checkpoints.raw_folder(folder)
    now, start = Weights(raw), Weights(start_folder)
    if device is None:
        keys = [k for k in now.where if k.endswith(".weight") and layer_name(k) in factors and k in start]
        size = sum(4 * start.numel(k) for k in keys)
        device = devices.math_device(2 * size + devices.factor_bytes(factors))
    layers = {}
    for key in now.where:
        name = layer_name(key)
        if key.endswith(".weight") and name in factors and key in start:
            layers[key] = (name, (now.get(key).to(device).float() - start.get(key).to(device).float()))
    if not layers:
        raise ValueError("fisher-pullback: no layer of this checkpoint has reference statistics")
    factors = {n: {side: f.to(device) for side, f in factors[n].items()} for n, _d in layers.values()}
    diagonals = {key: torch.outer(factors[n]["out"].full_diag, factors[n]["in"].full_diag)
                 for key, (n, _d) in layers.items()} if form == "diagonal" else {}

    def changed(c, key):
        name, delta = layers[key]
        if form == "diagonal":
            return delta / (1 + c * diagonals[key])
        root = math.sqrt(c)
        left = factors[name]["out"].solve(delta, root, normalized=False)
        return factors[name]["in"].solve(left.T, root, normalized=False).T

    before = float(sum((d * d).sum() for _n, d in layers.values()))

    def ratio(c):
        return math.sqrt(float(sum((changed(c, key) ** 2).sum() for key in layers)) / before)

    strength = bisect(ratio, keep)
    checkpoints.keep_raw(folder)
    for file_name, keys in now.files().items():
        tensors = {key: now.get(key) for key in keys}
        for key in keys:
            if key in layers:
                tensors[key] = (start.get(key).to(device).float() + changed(strength, key)).to(
                    tensors[key].dtype).cpu().contiguous()
        save_file(tensors, os.path.join(folder, file_name), metadata={"format": "pt"})
    return {"form": form, "strength": strength, "layers": len(layers), "kept": ratio(strength), "device": device}


# ---------------------------------------------------------------- M4 grafting

def graft(folder: str, start_folder: str, target_folder: str, out_folder: str, scale: float,
          device: str = "cpu") -> dict:
    """Write target + scale·(trained − start) as a full model folder (arXiv 2610.05872).

    For an adapter the change of a layer is s·B·A. Every file of the target model that holds no weights is copied, so
    the result has the target's configuration, tokenizer and chat template.
    """
    raw = folder  # the checkpoint as it stands, after averaging or pull-back
    target = Weights(target_folder)
    changes = {}
    if checkpoints.is_adapter(raw):
        tensors = load_file(os.path.join(raw, "adapter_model.safetensors"))
        scales = adapter_scales(raw, tensors)
        for name, (key_a, key_b) in adapter_pairs(tensors).items():
            changes[f"{name}.weight"] = lambda n=name, a=key_a, b=key_b: (
                scales[n] * tensors[b].to(device).float() @ tensors[a].to(device).float())
    else:
        now, start = Weights(raw), Weights(start_folder)
        for key in now.where:
            if key in start:
                changes[key] = lambda k=key: now.get(k).to(device).float() - start.get(k).to(device).float()
    tmp = f"{out_folder}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    grafted, missing = 0, [key for key in changes if key not in target]
    try:
        grafted = _write_graft(target, changes, tmp, scale, device)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    for name in os.listdir(target_folder):
        source = os.path.join(target_folder, name)
        if os.path.isfile(source) and not name.endswith(checkpoints.WEIGHTS) and name != "loaf-model.json":
            shutil.copy2(source, os.path.join(tmp, name))
    shutil.rmtree(out_folder, ignore_errors=True)
    os.replace(tmp, out_folder)
    return {"grafted": grafted, "missing": len(missing), "scale": scale, "target": target_folder, "out": out_folder}


def _write_graft(target: Weights, changes: dict, tmp: str, scale: float, device: str) -> int:
    grafted = 0
    for file_name, keys in target.files().items():
        tensors = {}
        for key in keys:
            value = target.get(key)
            if key in changes:
                delta = changes[key]()
                if delta.shape != value.shape:
                    raise ValueError(f"graft: {key} has shape {tuple(value.shape)} in the target and "
                                     f"{tuple(delta.shape)} in the change; the models are not of one family")
                value = (value.to(device).float() + scale * delta).to(value.dtype).cpu()
                grafted += 1
            tensors[key] = value.contiguous()
        save_file(tensors, os.path.join(tmp, file_name), metadata={"format": "pt"})
    return grafted
