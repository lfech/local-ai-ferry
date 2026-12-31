"""M14 self-probe: scale down update coordinates that conflict with the gradients of reference anchors and of the
model's own answers to probe inputs (CPLUS)."""

import contextlib
import json
import os
import random

import torch

from ..runtime import Module, unwrap

ID = "self-probe"
BATCH = 8  # sequences per forward pass when the preservation gradient is measured
CHUNK = 1 << 26  # elements of trained weights masked together in one foreach pass


# ---------------------------------------------------------------- before the run: the self-probe bank

def build_bank(model, tokenizer, texts, settings: dict, seed: int, log=print) -> dict:
    """The anchors and the self-probe bank S_A = {(x̃_j, ỹ_j)} of arXiv 2609.32771, Appendix C.1, for plain text.

    Anchors: `anchors` chunks of reference text of probe_tokens + answer_tokens tokens. Probe j: the frozen model reads
    `context` anchors (separated by the end-of-text token) and samples a new input x̃_j of probe_tokens tokens at the
    temperature T; its prediction ỹ_j is the greedy continuation of x̃_j alone, answer_tokens tokens. Duplicate inputs
    are dropped and generation continues until `probes` pairs exist (at most four times as many attempts).
    """
    from transformers import GenerationConfig
    from .. import data
    rng = random.Random(seed)
    texts = list(texts)
    rng.shuffle(texts)
    length = settings["probe_tokens"] + settings["answer_tokens"]
    anchors = [c for c in data.chunks(tokenizer, texts, length, length * settings["anchors"]) if len(c) == length]
    if len(anchors) < settings["context"]:
        raise ValueError(f"self-probe: the reference text gives {len(anchors)} anchors of {length} tokens, fewer than "
                         f"the context of {settings['context']}")
    end = tokenizer.eos_token_id
    pad = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else end
    device = next(model.parameters()).device

    # Exactly the requested number of new tokens (the end-of-text token is suppressed), so that every prompt of a
    # batch has the same length and needs no padding. Pure temperature sampling: no top-k, no top-p.
    sampled = GenerationConfig(max_new_tokens=settings["probe_tokens"], min_new_tokens=settings["probe_tokens"],
                               do_sample=True, temperature=settings["temperature"], top_k=0, top_p=1.0,
                               eos_token_id=end, pad_token_id=pad)
    greedy = GenerationConfig(max_new_tokens=settings["answer_tokens"], min_new_tokens=settings["answer_tokens"],
                              do_sample=False, eos_token_id=end, pad_token_id=pad)

    @torch.no_grad()
    def generate(prompts, config):
        ids = torch.tensor(prompts, device=device)
        out = model.generate(input_ids=ids, attention_mask=torch.ones_like(ids), generation_config=config)
        return out[:, ids.shape[1]:].tolist()

    torch.manual_seed(seed)
    model.eval()
    probes, answers, seen, attempts = [], [], set(), 0
    while len(probes) < settings["probes"] and attempts < 4 * settings["probes"]:
        count = min(BATCH * 4, 4 * settings["probes"] - attempts)
        attempts += count
        prompts = []
        for _ in range(count):
            context = rng.sample(anchors, settings["context"])
            prompts.append([t for anchor in context for t in anchor + [end]])
        new = []
        for x in generate(prompts, sampled):
            if tuple(x) not in seen:
                seen.add(tuple(x))
                new.append(x)
        if new:
            probes.extend(new)
            answers.extend(generate(new, greedy))
    probes, answers = probes[:settings["probes"]], answers[:settings["probes"]]
    if not probes:
        raise ValueError("self-probe: the start model generated no probe input")
    log(f"lotse self-probe: {len(anchors)} anchors, {len(probes)} self-probes from {attempts} attempts")
    return {"anchors": anchors, "probes": probes, "answers": answers, "seed": seed}


def prepare(step):
    """Builds the bank with the frozen start model, before training, and names it in the plan. The anchors come from
    the `fit` part of the reference text only: the evaluation measures forgetting on the `test` part. The bank depends
    only on the model, the reference text, the settings and the seed, so it is cached beside the statistics and built
    once for all runs that share them."""
    from .. import data, statistics
    from ..config import ConfigError
    reference = (step.plan.get("reference") or {}).get("dataset")
    if not reference:
        raise ConfigError(["self-probe takes its anchors from the reference text: set reference.dataset"])
    settings = step.plan["modules"][ID]
    seed = int(step.arguments.get("seed") or 42)  # MS-SWIFT's --seed, 42 by default as in MS-SWIFT
    cache = step.plan["reference"].get("cache") or os.path.join(step.work, "cache")
    os.makedirs(cache, exist_ok=True)
    key = statistics.cache_key(step.plan["model"], reference, {"kind": ID, **settings, "seed": seed, "part": "fit"})
    path = os.path.join(cache, f"{ID}-{key}.json")
    if os.path.isfile(path):
        step.log(f"lotse self-probe: cached {path}")
    else:
        model, tokenizer = statistics.load_model(step.plan["model"], step.device)
        bank = build_bank(model, tokenizer, data.read_reference(reference, "fit"), settings, seed, log=step.log)
        del model
        with open(path + ".tmp", "w", encoding="utf-8") as stream:
            json.dump(bank, stream)
        os.replace(path + ".tmp", path)
    step.plan["self_probe_bank"] = path


# ---------------------------------------------------------------- during the run

def sequence_losses(model, ids, first_target: int):
    """ℓ per sequence: the mean next-token cross-entropy of the tokens at positions ≥ first_target."""
    logits = model(input_ids=ids).logits[:, first_target - 1:-1].float()
    targets = ids[:, first_target:]
    losses = torch.nn.functional.cross_entropy(logits.transpose(1, 2), targets, reduction="none")
    return losses.mean(1)


def mean_gradient(model, params, ids, first_target: int):
    """∇θ of the mean over the sequences of ℓ, by torch.autograd.grad: the trainer's .grad stays untouched, and no
    gradient hook of a distributed wrapper fires."""
    total = [torch.zeros_like(p, dtype=torch.float32) for p in params]
    for start in range(0, ids.shape[0], BATCH):
        loss = sequence_losses(model, ids[start:start + BATCH], first_target).sum() / ids.shape[0]
        grads = torch.autograd.grad(loss, params, allow_unused=True)
        used = [(t, g.float()) for t, g in zip(total, grads) if g is not None]
        if used:
            torch._foreach_add_([t for t, _g in used], [g for _t, g in used])
    return total


class Runtime(Module):
    """CPLUS (arXiv 2609.32771). At the first step of every epoch, at the current weights θ_τ, the preservation
    gradient ĝ = λ·g_A + (1 − λ)·g_S is measured: g_A the mean gradient of the anchors' loss, g_S that of the
    self-probes' loss (the model's own greedy answers ỹ to its probe inputs x̃, loss on ỹ only); raw blend, λ = ½.
    Each step, the optimizer's proposal δ = θ̂ − θ is masked coordinate-wise: m = 𝕀[ĝ ⊙ δ ≤ 0] (1 keeps a
    collaborative coordinate), e_t = β·e_{t−1} + (1 − β)·m, m̄ = clip(e_t / (1 − βᵗ), 0, 1), θ ← θ + m̄ ⊙ δ (Eqs. 3–7).
    The mask only shrinks the update; the anchors and probes never enter the training loss. Adam's moments advance on
    the full proposal, as in the paper's Algorithm 1.

    Lotse's adaptation to its setting (the paper uses question–answer tasks): the anchors are chunks of the
    reference text (the "prior behaviour" Lotse protects is general text), their loss is the cross-entropy of every
    token; a probe input is text the start model writes after `context` anchors, its answer the start model's greedy
    continuation. Defaults from the paper: N = 512 probes, K = 2 anchors as context, T = 0.8, λ = ½, β = 0.9. The anchor
    count is a budget the paper sweeps (4 to 128) without a default; Lotse uses 32. probe_tokens and answer_tokens
    are Lotse's text interface. The preservation gradient is measured with dropout off (eval mode), which the paper
    does not specify.
    """

    def setup_optimizer(self, model, optimizer):
        self.model = unwrap(model)
        self.params = [p for group in optimizer.param_groups for p in group["params"] if p.requires_grad]
        path = self.run.plan.get("self_probe_bank")
        if not path:
            raise RuntimeError("self-probe: the plan names no self-probe bank (its prepare hook did not run)")
        with open(path, encoding="utf-8") as stream:
            bank = json.load(stream)
        device = self.params[0].device
        self.anchors = torch.tensor(bank["anchors"], device=device)
        self.prompt_length = len(bank["probes"][0])
        self.probes = torch.tensor([x + y for x, y in zip(bank["probes"], bank["answers"])], device=device)
        self.ema = [torch.zeros_like(p, dtype=torch.float32) for p in self.params]
        self.chunks, size = [[]], 0  # indices of the weights, CHUNK elements at most per chunk (or one weight)
        for i, p in enumerate(self.params):
            if self.chunks[-1] and size + p.numel() > CHUNK:
                self.chunks.append([])
                size = 0
            self.chunks[-1].append(i)
            size += p.numel()
        self.g_hat, self.epoch, self.step, self.before = None, None, 0, []

    def refresh(self):
        """ĝ = λ·∇L_anchors + (1 − λ)·∇L_probes at the current weights (Appendix C.4)."""
        trainer = self.run.trainer
        context = trainer.compute_loss_context_manager() if trainer is not None else contextlib.nullcontext()
        training = self.model.training
        self.model.eval()
        try:
            with torch.enable_grad(), context:
                g_a = mean_gradient(self.model, self.params, self.anchors, 1)
                g_s = mean_gradient(self.model, self.params, self.probes, self.prompt_length)
        finally:
            self.model.train(training)
        blend = self.settings["blend"]
        torch._foreach_mul_(g_a, blend)
        torch._foreach_add_(g_a, g_s, alpha=1 - blend)
        self.g_hat = g_a

    def before_step(self):
        trainer = self.run.trainer
        epoch = int(trainer.state.epoch + 1e-6) if trainer is not None and trainer.state.epoch is not None else 0
        if epoch != self.epoch:
            self.refresh()
            self.epoch = epoch
        with torch.no_grad():
            self.before = [p.detach().clone() for p in self.params]

    @torch.no_grad()
    def after_step(self):
        """Eqs. 3–7 with foreach operations, a chunk of at most CHUNK elements at a time (so full training does not
        hold several float32 copies of the whole model at once), without a host read: the share of conflicting
        coordinates is logged as a tensor (NaN, which is not logged, when nothing moved)."""
        self.step += 1
        beta = self.settings["smoothing"]
        correction = 1 - beta ** self.step
        conflicts = torch.zeros((), device=self.params[0].device)
        moved = torch.zeros((), device=self.params[0].device)
        for chunk in self.chunks:
            params = [self.params[i] for i in chunk]
            starts = [self.before[i].float() for i in chunk]
            ema = [self.ema[i] for i in chunk]
            delta = torch._foreach_sub([p.float() for p in params], starts)
            keep = [(product <= 0).float() for product in torch._foreach_mul([self.g_hat[i] for i in chunk], delta)]
            torch._foreach_mul_(ema, beta)
            torch._foreach_add_(ema, keep, alpha=1 - beta)
            mask = torch._foreach_div(ema, correction)
            torch._foreach_clamp_min_(mask, 0.0)
            torch._foreach_clamp_max_(mask, 1.0)
            new = torch._foreach_addcmul(starts, mask, delta)
            torch._foreach_copy_(params, [n.to(p.dtype) for n, p in zip(new, params)])
            for d, k in zip(delta, keep):
                changed = d != 0
                conflicts += (changed & (k == 0)).sum()
                moved += changed.sum()
        self.before = []
        self.run.metric("self_probe_conflicts", torch.where(moved > 0, conflicts / moved, torch.nan))
