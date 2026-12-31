"""M1 cost-placement: measure the training data's gradients and put LoRA only on the layers that carry the most
training signal per predicted side effect."""

import json
import os

ID = "cost-placement"


def prepare(step):
    from .. import data, pre, statistics
    settings = step.plan["modules"][ID]
    model, tokenizer = statistics.load_model(step.plan["model"], step.device)
    factors, _ = statistics.load(step.plan["statistics_file"], step.device)
    if settings.get("choose", "cost") == "random":
        # The control of the evidence (2604.17573): the same number of layers, chosen at random by the run's seed,
        # without measuring a gradient.
        chosen, scores = pre.random_placement(model, factors, settings["share"], int(step.arguments.get("seed") or 42),
                                              log=step.log)
    else:
        texts = data.read_rows(data.swift_datasets(step.arguments), limit=settings["rows"], seed=0)
        chosen, scores = pre.placement(model, tokenizer, factors, texts, settings["share"], log=step.log)
    del model
    with open(os.path.join(step.work, "placement.json"), "w", encoding="utf-8") as stream:
        json.dump({"chosen": chosen, "scores": scores}, stream, indent=2, sort_keys=True)
    step.plan["placement"] = chosen
    step.set("target_modules", chosen)
