"""Detect the MS-SWIFT model type and chat template of every model below /models.

Prints a JSON object by model path. Uses the MS-SWIFT registry of the worker image, the way the former web UI did. A
model whose type MS-SWIFT cannot match by itself falls back to the `model_type` of its config.json when the registry
knows that name; `explicit_type` then says that the training must pass it. `template` is the template to train with, or
None when nothing decides it; `decided_by` is registry (MS-SWIFT matches it by itself), chat_template (it writes the same
prompts as the model's own chat template) or configuration; `matches` lists the templates equal to the model's own one
(None: not compared) and `choices` the sensible ones to choose from.
"""

import json
import os
import sys

ROOT = "/models"


def folders():
    for name in sorted(os.listdir(ROOT)):
        path = f"{ROOT}/{name}"
        if name.startswith(".") or not os.path.isdir(path):
            continue
        if name == "hub":
            yield from (f"{path}/{sub}" for sub in sorted(os.listdir(path)) if os.path.isdir(f"{path}/{sub}"))
        else:
            yield path


# The conversations whose prompts are compared: without and with a system prompt, and with an earlier answer.
PROBES = ([("user", "Q1?")], [("system", "S1."), ("user", "Q1?")], [("user", "Q1?"), ("assistant", "A1."), ("user", "Q2?")])
# MS-SWIFT's placeholder for unknown models: it formats no chat in a training, so it never counts as a match.
PLACEHOLDER = "dummy"


def compare_templates(path, info, meta, candidates, registered):
    """`(exact, similar)`: the MS-SWIFT templates that write every probe conversation as the model's own chat template
    does, and those that do so only when the conversation has a system prompt (another default system prompt). The
    model type's candidates are tried first, the rest of the registry only when none of them is exact. (None, []) when
    the model has no readable chat template."""
    from swift.template import TEMPLATE_MAPPING, Template, get_template
    from transformers import AutoTokenizer

    probes = [[{"role": role, "content": text} for role, text in probe] for probe in PROBES]
    try:
        tokenizer = AutoTokenizer.from_pretrained(path, trust_remote_code=False, local_files_only=True)
        tokenizer.model_info, tokenizer.model_meta = info, meta
        own = [tokenizer.apply_chat_template(probe, tokenize=False, add_generation_prompt=True) for probe in probes]
    except Exception:
        return None, []

    def same(name):
        try:
            template = get_template(tokenizer, template_type=name)
            return [tokenizer.decode(template.encode({"messages": [dict(item) for item in probe]})["input_ids"]) == text
                    for probe, text in zip(probes, own)]
        except Exception:
            return [False] * len(probes)
    exact, similar = [], []
    # Outside the candidates only the plain text templates fit: the others need the code of their own model.
    others = [name for name in registered if name not in candidates and TEMPLATE_MAPPING[name].template_cls is Template]
    for names in (candidates, others):
        for name in names:
            if name == PLACEHOLDER:
                continue
            result = same(name)
            if all(result):
                exact.append(name)
            elif result[1]:
                similar.append(name)
        if exact:
            break
    return exact, similar


def choose_template(entry, model_type, candidates, exact, similar, registered):
    """Fill in the template of a model for which MS-SWIFT finds several or none: the one that equals the model's own chat
    template; among equal ones, and for a model without a chat template, the one named like the model type."""
    pool = exact if exact is not None else list(registered)
    if exact and len(exact) == 1:
        entry.update(template=exact[0], decided_by="chat_template")
    elif model_type in pool:
        entry.update(template=model_type, decided_by="chat_template" if exact else "configuration")
    entry["matches"] = exact
    entry["choices"] = list(dict.fromkeys([*(exact or []), *similar, *(c for c in candidates if c != PLACEHOLDER)]))


def detect(path, get_model_info_meta, get_template_meta, model_mapping, template_mapping, compare=compare_templates):
    entry = {"model_type": None, "explicit_type": False, "template": None, "decided_by": None, "matches": None,
             "choices": [], "error": None}
    try:
        try:
            info, meta = get_model_info_meta(path)
        except Exception:
            with open(f"{path}/config.json", encoding="utf-8") as stream:
                config_type = json.load(stream).get("model_type")
            if config_type not in model_mapping:
                raise
            info, meta = get_model_info_meta(path, model_type=config_type)
            entry["explicit_type"] = True
        entry["model_type"] = meta.model_type
        candidates = list(getattr(meta, "candidate_templates", None) or [])
        try:
            found = get_template_meta(info, meta, template_type=None).template_type
            entry.update(template=found, decided_by="registry", choices=list(dict.fromkeys([found, *candidates])))
        except Exception:
            exact, similar = compare(path, info, meta, candidates, list(template_mapping))
            choose_template(entry, meta.model_type, candidates, exact, similar, template_mapping)
    except Exception as exc:
        entry["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    return entry


def main():
    from swift.model import MODEL_MAPPING, get_model_info_meta
    from swift.template import TEMPLATE_MAPPING
    from swift.template.register import get_template_meta

    json.dump({path: detect(path, get_model_info_meta, get_template_meta, MODEL_MAPPING, TEMPLATE_MAPPING)
               for path in folders()}, sys.__stdout__)
    sys.__stdout__.write("\n")


if __name__ == "__main__":
    main()
