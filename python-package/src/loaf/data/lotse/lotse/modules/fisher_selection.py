"""M6a fisher-selection: continued pre-training on the rows chosen by their Fisher-weighted gradients (arXiv 2610.02593)
instead of on every row.

Every row x gets its next-token gradient g(x) at the start model, seen in two views of the reference Fisher Λ:

    anchor   g_anc(x) = √Λ ⊙ g(x)          what general text is sensitive to: covering it keeps the old skills
    frontier g_fr(x)  = g(x) ⊘ √max(Λ, ε)   what general text does not use: covering it is new knowledge

and the chosen set S of the requested size maximizes the monotone submodular objective (Eq. 3)

    f(S) = logdet(I + β Σ_S g_anc g_ancᵀ) + α · logdet(I + γ Σ_S g_fr g_frᵀ)

greedily (the paper's offline variant, (1 − 1/e) of the optimum). Both views are first reduced to `dimension`
coordinates by a random sign projection.
"""

import json
import math
import os

import torch

ID = "fisher-selection"
SEED = 0
ATTENTION = ("q_proj", "k_proj", "v_proj", "o_proj")
FLOOR_SAMPLES = 1 << 20


# ---------------------------------------------------------------- rows

def dataset_rows(paths: list[str]) -> tuple[list[dict], list[str], int]:
    """`(rows, texts, budget)` of the local dataset files: every row with text once, and the number of rows that
    MS-SWIFT would take from them (a file's `#N` suffix, else its rows)."""
    from .. import data
    rows, texts, budget = [], [], 0
    for path in paths:
        file_rows = []
        with open(data.SAMPLE_SUFFIX.sub("", path), encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    row = json.loads(line)
                    text = data.row_text(row)
                    if text.strip():
                        file_rows.append(row)
                        texts.append(text)
        rows += file_rows
        suffix = data.SAMPLE_SUFFIX.search(path)
        budget += int(suffix.group()[1:]) if suffix else len(file_rows)
    return rows, texts, budget


# ---------------------------------------------------------------- the two views

def fisher_floor(diagonals: dict, seed: int = SEED) -> float:
    """ε: the median of Λ_ij = G_ii Σ_jj over every entry of the layers (the paper's default floor), from at most
    FLOOR_SAMPLES entries drawn with `seed`."""
    total = sum(g.numel() * s.numel() for g, s in diagonals.values())
    generator = torch.Generator().manual_seed(seed)
    values = []
    for g, s in diagonals.values():
        g, s = g.float().cpu(), s.float().cpu()
        size = g.numel() * s.numel()
        if total <= FLOOR_SAMPLES:
            values.append(torch.outer(g, s).reshape(-1))
        else:
            count = max(1, math.ceil(FLOOR_SAMPLES * size / total))
            i = torch.randint(0, g.numel(), (count,), generator=generator)
            j = torch.randint(0, s.numel(), (count,), generator=generator)
            values.append(g[i] * s[j])
    return float(torch.cat(values).median())


class Views:
    """The projected anchor and frontier views of a layer gradient g (out × in).

    Λ is the diagonal of the reference Fisher in its K-FAC form G ⊗ Σ: Λ_ij = G_ii Σ_jj. Each view is reduced by an
    independent random sign projection per layer, R_outᵀ view R_in / √(p q) with R_out (out × p) and R_in (in × q)
    of ±1 entries, which keeps squared norms and inner products in expectation; the layers' blocks are
    concatenated.
    """

    def __init__(self, factors: dict, names: list[str], dimension: int, device, seed: int = SEED):
        self.names = names
        side = max(1, int(math.sqrt(dimension / max(len(names), 1))))
        generator = torch.Generator().manual_seed(seed)
        self.diagonals, self.signs = {}, {}
        for name in names:
            g, s = factors[name]["out"].full_diag.float(), factors[name]["in"].full_diag.float()
            self.diagonals[name] = (g.clamp_min(0).to(device), s.clamp_min(0).to(device))
            p, q = min(side, g.numel()), min(side, s.numel())
            r_out = torch.randint(0, 2, (g.numel(), p), generator=generator).float() * 2 - 1
            r_in = torch.randint(0, 2, (s.numel(), q), generator=generator).float() * 2 - 1
            self.signs[name] = (r_out.to(device), r_in.to(device))
        self.floor = fisher_floor(self.diagonals, seed)

    @staticmethod
    def project(view, signs):
        """R_outᵀ view R_in / √(p q) for a batch of views (rows × out × in), flattened per row."""
        r_out, r_in = signs
        return (r_out.T @ view @ r_in).reshape(view.shape[0], -1) / math.sqrt(r_out.shape[1] * r_in.shape[1])

    def layer(self, name: str, g: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        """The projected anchor and frontier blocks of one layer for a batch of gradients (rows × out × in)."""
        g = g.float()
        d_out, d_in = self.diagonals[name]
        anchor = self.project(d_out.sqrt()[:, None] * g * d_in.sqrt()[None, :], self.signs[name])
        fisher = torch.outer(d_out, d_in).clamp_min(self.floor)
        return anchor, self.project(g / fisher.sqrt(), self.signs[name])

    def __call__(self, gradients: dict) -> tuple[torch.Tensor, torch.Tensor]:
        """Both views of one row's gradients `{name: out × in}`."""
        blocks = [self.layer(name, gradients[name][None]) for name in self.names]
        return torch.cat([a[0] for a, _f in blocks]), torch.cat([f[0] for _a, f in blocks])


def unit_scale(views: torch.Tensor) -> torch.Tensor:
    """The views divided by one number, so that their mean squared norm is 1: relative norms stay (the paper keeps
    the norms as the importance of a single row), and β, γ mean the same for every model."""
    mean = views.pow(2).sum(1).mean()
    return torch.where(mean > 0, views / mean.clamp_min(1e-30).sqrt(), views)


# ---------------------------------------------------------------- the greedy maximization

def greedy(anchor: torch.Tensor, frontier: torch.Tensor, count: int, frontier_weight: float, beta: float,
           gamma: float) -> tuple[list[int], list[float]]:
    """The rows chosen greedily for f(S) = logdet(I + β A_S A_Sᵀ) + α logdet(I + γ F_S F_Sᵀ), in the order of
    choice, and the gain of each.

    logdet(I_d + β Σ_S v vᵀ) = logdet(L_S) for the kernel L = I_N + β V Vᵀ, and the gain of a row given S is
    log of its conditional variance in L. These are kept for every row by an incremental Cholesky factorization
    (the fast greedy MAP of determinantal point processes), O(N · count) memory, no d × d matrix. The loop stays
    on the views' device: the chosen index is a device tensor, read once at the end.
    """
    rows = anchor.shape[0]
    count = min(count, rows)
    states = []
    for views, scale in ((anchor.float(), beta), (frontier.float(), gamma)):
        variance = 1 + scale * views.pow(2).sum(1)
        states.append((views, scale, variance, torch.zeros(rows, count, device=views.device)))
    weights = (1.0, frontier_weight)
    device = anchor.device
    taken = torch.zeros(rows, dtype=torch.bool, device=device)
    chosen = torch.zeros(count, dtype=torch.long, device=device)
    gains = torch.zeros(count, device=device)
    one = torch.ones(1, device=device)
    for step in range(count):
        score = sum(w * s[2].clamp_min(1).log() for w, s in zip(weights, states))
        score = score.masked_fill(taken, -math.inf)
        j = torch.argmax(score).reshape(1)
        chosen[step:step + 1] = j
        gains[step:step + 1] = score.index_select(0, j)
        taken.index_fill_(0, j, True)
        for views, scale, variance, cholesky in states:
            column = scale * (views @ views.index_select(0, j)[0])  # L[:, j] off the diagonal
            column.index_add_(0, j, one)
            mixed = cholesky[:, :step] @ cholesky.index_select(0, j)[0, :step]
            e = (column - mixed) / variance.index_select(0, j).clamp_min(1).sqrt()
            cholesky[:, step] = e
            variance -= e * e
    return chosen.tolist(), gains.tolist()


def objective(anchor, frontier, chosen, frontier_weight, beta, gamma) -> float:
    """f(S) computed directly, for checks."""
    def term(views, scale):
        v = views[chosen].double()
        return float(torch.logdet(torch.eye(len(chosen), dtype=torch.float64) + scale * v @ v.T))
    return term(anchor, beta) + frontier_weight * term(frontier, gamma)


# ---------------------------------------------------------------- the module

def layer_names(model, factors: dict, which: str) -> list[str]:
    from .. import statistics
    names = [n for n in statistics.linear_layers(model) if n in factors]
    if which == "attention":
        names = [n for n in names if n.split(".")[-1] in ATTENTION]
        if not names:
            raise ValueError("fisher-selection: the model has no attention projections named "
                             f"{', '.join(ATTENTION)}; use layers \"all\"")
    return names


def score_rows(model, tokenizer, factors: dict, texts: list[str], settings: dict, max_length: int,
               log=print, budget: int | None = None) -> tuple[torch.Tensor, torch.Tensor]:
    """The unit-scaled anchor and frontier views of every row (N × d each), on the model's device.

    The gradient of a row is its mean next-token loss's, ∂ℓ(x)/∂W = Σ_t δ_t x_tᵀ / n with x_t the layer's input and
    δ_t the gradient of its output. Rows are padded on the right into batches of at most `budget` positions (default
    `pre.batch_tokens`) and of so few rows that one layer's per-row gradients stay within `pre.element_budget`; the
    hooks keep each layer's inputs and output gradients, so one backward pass gives every row's own gradient
    (exact: with the attention mask and causal attention a row sees only itself, and padding gets no gradient). A row
    of fewer than two tokens has no gradient: its views are zero.
    """
    from .. import pre, statistics
    names = layer_names(model, factors, settings["layers"])
    device = next(model.parameters()).device
    views = Views(factors, names, settings["dimension"], device)
    layers = statistics.linear_layers(model)
    encoded = [tokenizer(text, add_special_tokens=False)["input_ids"][:max_length] for text in texts]
    usable = [i for i, ids in enumerate(encoded) if len(ids) >= 2]
    width = sum(views.signs[n][0].shape[1] * views.signs[n][1].shape[1] for n in names)
    anchor = torch.zeros(len(texts), width, device=device)
    frontier = torch.zeros(len(texts), width, device=device)
    inputs, blocks = {}, {}

    def keep_input(name):
        def hook(_module, args, output):
            inputs[name] = args[0].detach()

            def on_grad(grad):  # δ of every row: rows × positions × out
                g = torch.bmm(grad.float().transpose(1, 2), inputs.pop(name).float())
                blocks[name] = views.layer(name, g)
            output.register_hook(on_grad)
        return hook

    flags = [p.requires_grad for p in model.parameters()]
    model.requires_grad_(False)
    was = model.training
    model.eval()
    handles = [layers[n].register_forward_hook(keep_input(n)) for n in names]
    handles.append(model.get_input_embeddings().register_forward_hook(lambda _m, _i, out: out.requires_grad_(True)))
    scored = 0
    try:
        largest = max(layers[n].weight.numel() for n in names)
        groups = pre.batches([encoded[i] for i in usable], budget or pre.batch_tokens(model, max_length),
                             max(1, pre.element_budget(device) // largest))
        for number, group in enumerate(groups):
            rows = [usable[i] for i in group]
            ids, mask, targets = pre.padded([encoded[i] for i in rows], device)
            per_row = torch.tensor([len(encoded[i]) - 1 for i in rows], dtype=torch.float32).to(device)
            with torch.enable_grad():
                logits = model(input_ids=ids, attention_mask=mask).logits.float()
                token_loss = torch.nn.functional.cross_entropy(logits.reshape(-1, logits.shape[-1]),
                                                               targets.reshape(-1), ignore_index=-100,
                                                               reduction="none").reshape(ids.shape)
                (token_loss.sum(1) / per_row).sum().backward()
            index = torch.tensor(rows).to(device)
            anchor[index] = torch.cat([blocks[n][0] for n in names], 1)
            frontier[index] = torch.cat([blocks[n][1] for n in names], 1)
            blocks.clear()
            scored += len(rows)
            if (number + 1) % 100 == 0:
                log(f"lotse Fisher selection: {scored}/{len(texts)} rows scored")
    finally:
        for handle in handles:
            handle.remove()
        for parameter, flag in zip(model.parameters(), flags):
            parameter.requires_grad_(flag)
        model.train(was)
    return unit_scale(anchor), unit_scale(frontier)


def prepare(step):
    """Scores the rows of the run's local datasets, writes the chosen ones to the work folder and trains on them."""
    from .. import data, statistics
    settings = step.plan["modules"][ID]
    paths = data.swift_datasets(step.arguments)
    if not paths:
        raise ValueError("fisher-selection needs local JSONL training datasets")
    rows, texts, budget = dataset_rows(paths)
    count = max(1, round(settings["share"] * budget))
    if settings.get("score", "fisher") == "random":
        # The control of the evidence: the same number of rows at random by the run's seed, nothing measured.
        import random
        seed = int(step.arguments.get("seed") or 42)
        chosen, gains = sorted(random.Random(seed).sample(range(len(rows)), min(count, len(rows)))), []
    else:
        max_length = int(step.arguments.get("max_length") or 2048)
        model, tokenizer = statistics.load_model(step.plan["model"], step.device)
        factors, _ = statistics.load(step.plan["statistics_file"], step.device)
        anchor, frontier = score_rows(model, tokenizer, factors, texts, settings, max_length, step.log)
        del model
        chosen, gains = greedy(anchor, frontier, count, settings["frontier_weight"], settings["scale"],
                               settings["scale"])
    path = os.path.join(step.work, "fisher-selection.jsonl")
    with open(path, "w", encoding="utf-8") as stream:
        for index in sorted(chosen):
            stream.write(json.dumps(rows[index], ensure_ascii=False) + "\n")
    with open(os.path.join(step.work, "fisher-selection.json"), "w", encoding="utf-8") as stream:
        json.dump({"rows": len(rows), "budget": budget, "chosen": chosen, "gains": gains}, stream)
    # More rows wanted than there are (a `#N` above the file's size): MS-SWIFT repeats the chosen ones.
    dataset = f"{path}#{count}" if count > len(chosen) else path
    step.set("dataset", [dataset, *_other_datasets(step.arguments, paths)])
    step.plan["selection_file"] = path
    step.log(f"lotse Fisher selection: {len(chosen)} of {len(rows)} rows (budget {budget}), "
             f"objective {sum(gains):.2f}")


def _other_datasets(arguments: dict, local: list[str]) -> list[str]:
    """The datasets of the run that are not local files (hub names), which stay as they are."""
    values = arguments.get("dataset") or []
    values = values if isinstance(values, list) else [values]
    return [v for v in values if v not in local]
