"""One evaluator for every arm: what a run learned and what it cost.

- **gain**: the drop of the next-token loss on held-out rows (answers only where a row has a question), in nats per
  token, from the start model to the trained one;
- **forgetting**: the KL divergence KL(start ‖ trained) per token on the test part of the reference text: rows that
  no arm trained on and that no module saw (`data.read_reference`).

An adapter is evaluated on its start model with the adapter switched on and off, so only one copy of the weights is
loaded; a full model or a grafted model is compared with its own start model.
"""

import json
import os

import torch

from . import checkpoints, data, statistics


def qa_pair(row: dict) -> tuple[str, str]:
    """`(head, answer)` of a row, the head ending where the scored answer begins: a completion row
    (`context`, `continuation`) joins as it is; a conversation or a question joins its answer after a line break; a
    plain text row is all answer."""
    if isinstance(row.get("context"), str) and isinstance(row.get("continuation"), str):
        return row["context"], row["continuation"]
    messages = row.get("messages") or row.get("conversations")
    if isinstance(messages, list) and messages:
        turns = [(m.get("role") or m.get("from"), m.get("content") or m.get("value")) for m in messages]
        answers = [i for i, (role, text) in enumerate(turns) if role in ("assistant", "gpt") and isinstance(text, str)]
        if answers:
            last = answers[-1]
            prompt = "\n".join(t for _r, t in turns[:last] if isinstance(t, str))
            return (prompt + "\n" if prompt else ""), turns[last][1]
    for q in data.QUESTION_KEYS:
        for a in data.ANSWER_KEYS:
            if isinstance(row.get(q), str) and isinstance(row.get(a), str):
                return row[q] + "\n", row[a]
    return "", data.row_text(row)


def read_pairs(paths, limit: int) -> list[tuple[str, str]]:
    pairs = []
    for path in paths:
        with open(data.SAMPLE_SUFFIX.sub("", path), encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    pairs.append(qa_pair(json.loads(line)))
                if len(pairs) >= limit:
                    return pairs
    return pairs


# Tokens per forward pass. The float32 log-probabilities of 2048 tokens over Qwen3's 151,936 words take 1.2 GB, and
# the divergence holds three such tensors at once.
ANSWER_TOKENS = 4096
KL_TOKENS = 2048


def batches(lengths: list[int], tokens: int) -> list[list[int]]:
    """The indices of rows in batches of at most `tokens` padded tokens (rows × longest), longest rows first; a row
    longer than `tokens` forms a batch of its own."""
    order = sorted(range(len(lengths)), key=lambda i: -lengths[i])
    out = []
    for i in order:
        # Longest first, so the first row of a batch sets its width.
        if out and lengths[out[-1][0]] * (len(out[-1]) + 1) <= tokens:
            out[-1].append(i)
        else:
            out.append([i])
    return out


def padded(rows: list[list[int]], device) -> tuple[torch.Tensor, torch.Tensor]:
    """Rows padded on the right (`input_ids`, `attention_mask`): positions stay those of the unpadded rows, and with
    the causal mask no real token sees the padding."""
    width = max(len(r) for r in rows)
    ids = torch.zeros(len(rows), width, dtype=torch.long)
    mask = torch.zeros(len(rows), width, dtype=torch.long)
    for i, row in enumerate(rows):
        ids[i, :len(row)] = torch.tensor(row, dtype=torch.long)
        mask[i, :len(row)] = 1
    return ids.to(device), mask.to(device)


@torch.no_grad()
def answer_loss(model, tokenizer, pairs, max_length: int = 512, tokens: int = ANSWER_TOKENS) -> float:
    """Mean next-token loss over the answer tokens, in padded batches; the sum stays on the device until the end."""
    device = next(model.parameters()).device
    rows, starts = [], []
    for prompt, answer in pairs:
        head = tokenizer(prompt, add_special_tokens=False)["input_ids"] if prompt else []
        tail = tokenizer(answer, add_special_tokens=False)["input_ids"]
        ids = (head + tail)[:max_length]
        if len(ids) < 2 or len(head) >= len(ids):
            continue
        rows.append(ids)
        starts.append(max(len(head) - 1, 0))  # the first position whose next token is scored
    total = torch.zeros((), dtype=torch.float64, device=device)
    count = 0
    for group in batches([len(r) for r in rows], tokens):
        ids, mask = padded([rows[i] for i in group], "cpu")
        targets = torch.full((ids.shape[0], ids.shape[1] - 1), -100, dtype=torch.long)
        for j, i in enumerate(group):
            targets[j, starts[i]:len(rows[i]) - 1] = ids[j, starts[i] + 1:len(rows[i])]
        ids, mask, targets = ids.to(device), mask.to(device), targets.to(device)
        scored = targets != -100
        logits = model(input_ids=ids, attention_mask=mask).logits[:, :-1]
        total += torch.nn.functional.cross_entropy(logits[scored].float(), targets[scored], reduction="sum").double()
        count += sum(len(rows[i]) - 1 - starts[i] for i in group)
    return float(total) / max(count, 1)


def log_probs(model, ids: torch.Tensor, mask: torch.Tensor | None = None) -> torch.Tensor:
    return torch.log_softmax(model(input_ids=ids, attention_mask=mask).logits.float(), -1)


@torch.no_grad()
def kl(start_model, trained_model, chunks, same_model_adapter: bool = False, tokens: int = KL_TOKENS) -> float:
    """Mean KL(start ‖ trained) per token over the chunks, in padded batches."""
    device = next(trained_model.parameters()).device
    total = torch.zeros((), dtype=torch.float64, device=device)
    count = 0
    for group in batches([len(c) for c in chunks], tokens):
        ids, mask = padded([list(chunks[i]) for i in group], device)
        now = log_probs(trained_model, ids, mask)
        if same_model_adapter:
            with trained_model.disable_adapter():
                start = log_probs(trained_model, ids, mask)
        else:
            start = log_probs(start_model, ids, mask)
        per_token = torch.nn.functional.kl_div(now, start, reduction="none", log_target=True).sum(-1)
        del now, start
        total += (per_token * mask).sum().double()
        count += sum(len(chunks[i]) for i in group)
    return float(total) / max(count, 1)


def evaluate(start_folder: str, trained: str, reference: str, heldout: list[str], *, kl_tokens: int = 20000,
             rows: int = 200, device: str | None = None, measures: dict | None = None,
             kl_extra: dict | None = None) -> dict:
    """`{gain, loss_start, loss_trained, kl, kl_tokens, rows}` of a checkpoint or model folder against its start;
    with `kl_tokens` 0 the gain only (`kl` None). `measures` adds further gains on other held-out files, with the
    same models: `{"cloze": [files]}` adds `cloze_gain`, `cloze_loss_start`, `cloze_loss_trained`, `cloze_rows`.
    `kl_extra` adds forgetting on texts that no module reads, every row of each file: `{"wiki": file}` adds `kl_wiki`
    and `kl_wiki_tokens`, with the same token budget as `kl`."""
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    model, tokenizer = statistics.load_model(start_folder, device)
    model.eval()
    chunks = (data.chunks(tokenizer, data.read_reference(reference, "test", limit=4000, seed=7), 512, kl_tokens)
              if kl_tokens > 0 else [])
    pairs = read_pairs(heldout, rows)
    extra_chunks = {name: data.chunks(tokenizer, data.read_rows([path]), 512, kl_tokens or 20000)
                    for name, path in (kl_extra or {}).items()}
    extra = {name: read_pairs(files, rows) for name, files in (measures or {}).items()}
    loss_start = answer_loss(model, tokenizer, pairs)
    extra_start = {name: answer_loss(model, tokenizer, p) for name, p in extra.items()}
    if checkpoints.is_adapter(trained):
        from peft import PeftModel
        tuned = PeftModel.from_pretrained(model, trained).to(device)
        tuned.eval()
        divergence = kl(None, tuned, chunks, same_model_adapter=True) if chunks else None
        extra_kl = {name: kl(None, tuned, c, same_model_adapter=True) for name, c in extra_chunks.items()}
    else:
        tuned, _ = statistics.load_model(trained, device)
        tuned.eval()
        divergence = kl(model, tuned, chunks) if chunks else None
        extra_kl = {name: kl(model, tuned, c) for name, c in extra_chunks.items()}
    loss_trained = answer_loss(tuned, tokenizer, pairs)
    result = {"gain": loss_start - loss_trained, "loss_start": loss_start, "loss_trained": loss_trained,
              "kl": divergence, "kl_tokens": sum(len(c) for c in chunks), "rows": len(pairs),
              "trained": os.path.abspath(trained), "start": os.path.abspath(start_folder)}
    for name, c in extra_chunks.items():
        result.update({f"kl_{name}": extra_kl[name], f"kl_{name}_tokens": sum(len(x) for x in c)})
    for name, p in extra.items():
        trained_loss = answer_loss(tuned, tokenizer, p)
        result.update({f"{name}_gain": extra_start[name] - trained_loss, f"{name}_loss_start": extra_start[name],
                       f"{name}_loss_trained": trained_loss, f"{name}_rows": len(p)})
    return result
