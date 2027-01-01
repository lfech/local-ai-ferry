"""M0: the reference statistics, Σ and G for every linear layer of the model, measured on general reference text.

One file per model and reference text, cached by a digest of both, so that every run and every module of a run read
the same price list. Layers are measured in groups whose accumulators fit `budget_mib`, one pass over the text per
group, so a larger model needs more passes, not more memory.
"""

import hashlib
import json
import os
import time

import torch

from . import data
from .factors import Factor

FORMAT = 1
SKIPPED = ("lm_head", "embed_tokens", "embed_out", "wte", "wpe")


def canonical(name: str) -> str:
    """The layer name without the wrappers of PEFT, so that statistics and adapters agree."""
    for prefix in ("base_model.model.", "_orig_mod."):
        if name.startswith(prefix):
            name = name[len(prefix):]
    return name.removesuffix(".base_layer")


def linear_layers(model) -> dict[str, torch.nn.Linear]:
    """The linear layers that Lotse prices, by canonical name: every nn.Linear but the output head."""
    found = {}
    for name, module in model.named_modules():
        if isinstance(module, torch.nn.Linear) and not any(part in SKIPPED for part in name.split(".")):
            if ".lora_" in name or name.endswith(("lora_A", "lora_B")):
                continue
            found[canonical(name)] = module
    return found


def model_digest(folder: str) -> str:
    """A digest of a model folder: its record file when loaf wrote one, else config, names and sizes of the weights."""
    digest = hashlib.sha256()
    for record in ("loaf-model.json", "loaf-download.json"):
        if os.path.isfile(os.path.join(folder, record)):
            with open(os.path.join(folder, record), "rb") as stream:
                digest.update(stream.read())
            return digest.hexdigest()
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if name == "config.json":
            with open(path, "rb") as stream:
                digest.update(stream.read())
        elif name.endswith((".safetensors", ".bin")):
            digest.update(f"{name}:{os.path.getsize(path)}".encode())
    return digest.hexdigest()


def file_digest(path: str) -> str:
    digest = hashlib.sha256()
    with open(data.SAMPLE_SUFFIX.sub("", path), "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def cache_key(model_folder: str, reference: str, settings: dict) -> str:
    text = json.dumps({"format": FORMAT, "model": model_digest(model_folder), "reference": file_digest(reference),
                       **settings}, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def groups(layers: dict, budget_mib: float) -> list[list[str]]:
    """The layer names in groups whose fp32 accumulators (in² + out²) fit the budget; a group holds one layer at least."""
    out, current, used = [], [], 0.0
    for name, layer in layers.items():
        size = 4 * (layer.in_features ** 2 + layer.out_features ** 2) / 2 ** 20
        if current and used + size > budget_mib:
            out.append(current)
            current, used = [], 0.0
        current.append(name)
        used += size
    if current:
        out.append(current)
    return out


def _accumulate_inputs(store, name):
    def hook(_module, inputs, _output):
        x = inputs[0].detach().reshape(-1, inputs[0].shape[-1]).float()
        store[name] += x.T @ x
    return hook


def default_budget(device) -> float:
    """MiB for the accumulators of one group: a third of the free GPU memory, at most 4 GiB; 1 GiB on the CPU."""
    if torch.device(device).type != "cuda":
        return 1024.0
    free, _total = torch.cuda.mem_get_info(device)
    return max(256.0, min(4096.0, free / 2 ** 20 / 3))


def measure(model, token_chunks, *, rank: int = 64, fisher: str = "sampled", batch: int = 1, seed: int = 0,
            budget_mib: float | None = None, log=print) -> dict:
    """The statistics of every linear layer of `model` on the chunks: `{name: {"in": Factor, "out": Factor}}`.

    Σ = E[x xᵀ] over the input rows, G = E[g gᵀ] over the output gradients of the summed next-token loss, with labels
    drawn from the model itself (`sampled`, the true Fisher) or the text's own next tokens (`empirical`).
    """
    if fisher not in ("sampled", "empirical"):
        raise ValueError(f"fisher must be sampled or empirical, not {fisher}")
    device = next(model.parameters()).device
    was_training = model.training
    model.eval()
    flags = [p.requires_grad for p in model.parameters()]
    model.requires_grad_(False)
    layers = linear_layers(model)
    embeddings = model.get_input_embeddings()
    result = {}
    generator = torch.Generator(device=device).manual_seed(seed)
    try:
        # One sequence at a time by default: the logits of a 150k vocabulary dominate the memory, not the model.
        plan = groups(layers, budget_mib if budget_mib is not None else default_budget(device))
        for number, names in enumerate(plan, 1):
            started = time.time()
            sigma = {n: torch.zeros(layers[n].in_features, layers[n].in_features, device=device) for n in names}
            gram = {n: torch.zeros(layers[n].out_features, layers[n].out_features, device=device) for n in names}
            handles = [layers[n].register_forward_hook(_accumulate_inputs(sigma, n)) for n in names]

            def output_hook(target):
                def hook(_module, _inputs, output):
                    def on_grad(grad):
                        g = grad.detach().reshape(-1, grad.shape[-1]).float()
                        target.add_(g.T @ g)
                    output.register_hook(on_grad)
                return hook

            handles += [layers[n].register_forward_hook(output_hook(gram[n])) for n in names]
            handles.append(embeddings.register_forward_hook(lambda _m, _i, out: out.requires_grad_(True)))
            tokens = 0
            try:
                for start in range(0, len(token_chunks), batch):
                    part = token_chunks[start:start + batch]
                    width = max(len(c) for c in part)
                    ids = torch.full((len(part), width), 0, dtype=torch.long, device=device)
                    mask = torch.zeros_like(ids)
                    for row, chunk in enumerate(part):
                        ids[row, :len(chunk)] = torch.tensor(chunk, device=device)
                        mask[row, :len(chunk)] = 1
                    with torch.enable_grad():
                        logits = model(input_ids=ids, attention_mask=mask).logits.float()
                        if fisher == "sampled":
                            with torch.no_grad():
                                probs = torch.softmax(logits, -1).reshape(-1, logits.shape[-1])
                                labels = torch.multinomial(probs, 1, generator=generator).reshape(ids.shape)
                            valid = mask.bool()
                        else:
                            labels = torch.roll(ids, -1, 1)
                            valid = mask.bool() & torch.roll(mask, -1, 1).bool()
                            valid[:, -1] = False
                        loss = torch.nn.functional.cross_entropy(logits[valid], labels[valid], reduction="sum")
                        loss.backward()
                    tokens += int(mask.sum())
            finally:
                for handle in handles:
                    handle.remove()
            for n in names:
                result[n] = {"in": Factor.from_matrix(sigma[n] / tokens, rank),
                             "out": Factor.from_matrix(gram[n] / tokens, rank)}
            del sigma, gram
            log(f"lotse statistics: group {number}/{len(plan)}, {len(names)} layers, {tokens} tokens, "
                f"{time.time() - started:.1f} s")
    finally:
        for parameter, flag in zip(model.parameters(), flags):
            parameter.requires_grad_(flag)
        model.train(was_training)
    return result


def save(path: str, factors: dict, meta: dict):
    tmp = f"{path}.tmp"
    torch.save({"format": FORMAT, "meta": meta,
                "layers": {n: {"in": f["in"].save(), "out": f["out"].save()} for n, f in factors.items()}}, tmp)
    os.replace(tmp, path)


def load(path: str, device=None) -> tuple[dict, dict]:
    """`(factors, meta)` of a statistics file."""
    document = torch.load(path, map_location="cpu", weights_only=True)
    if document.get("format") != FORMAT:
        raise ValueError(f"{path} has statistics format {document.get('format')}, this Lotse reads {FORMAT}")
    factors = {n: {"in": Factor.load(f["in"], device), "out": Factor.load(f["out"], device)}
               for n, f in document["layers"].items()}
    return factors, document["meta"]


def load_model(folder: str, device: str):
    """The model and tokenizer of a local folder, in bfloat16 on a GPU and float32 on the CPU."""
    from transformers import AutoModelForCausalLM, AutoTokenizer
    dtype = torch.bfloat16 if device.startswith("cuda") else torch.float32
    tokenizer = AutoTokenizer.from_pretrained(folder)
    model = AutoModelForCausalLM.from_pretrained(folder, dtype=dtype).to(device)
    return model, tokenizer


def ensure(model_folder: str, reference: str, settings: dict, cache_folder: str, *, device: str,
           max_length: int = 1024, log=print) -> str:
    """The path of the statistics file for the model and reference text; measured once and cached."""
    os.makedirs(cache_folder, exist_ok=True)
    key = cache_key(model_folder, reference, {**settings, "max_length": max_length, "part": "fit"})
    path = os.path.join(cache_folder, f"statistics-{key}.pt")
    if os.path.isfile(path):
        log(f"lotse statistics: cached {path}")
        return path
    model, tokenizer = load_model(model_folder, device)
    texts = data.read_reference(reference, "fit")
    token_chunks = data.chunks(tokenizer, texts, max_length, settings["tokens"])
    if not token_chunks:
        raise ValueError(f"the reference text {reference} holds no text")
    factors = measure(model, token_chunks, rank=settings["rank"], fisher=settings["fisher"], log=log)
    save(path, factors, {"model": model_folder, "reference": reference, "part": "fit", "settings": settings,
                         "tokens": sum(len(c) for c in token_chunks), "max_length": max_length})
    del model
    if device.startswith("cuda"):
        torch.cuda.empty_cache()
    return path
