"""M10 tfidf-loss: every token's loss weighted by tf·idf."""

import os

import torch

from ..runtime import Module

ID = "tfidf-loss"


def prepare(step):
    """The document frequencies of the training data, the idf table that the loss reads."""
    from transformers import AutoConfig, AutoTokenizer
    from .. import data, pre
    tokenizer = AutoTokenizer.from_pretrained(step.plan["model"])
    vocabulary = AutoConfig.from_pretrained(step.plan["model"]).vocab_size
    step.plan["idf_file"] = os.path.join(step.work, "idf.pt")
    rows = pre.write_idf(step.plan["idf_file"], tokenizer, data.swift_datasets(step.arguments), vocabulary)
    step.log(f"lotse information-weighted loss: document frequencies of {rows} rows")


class Runtime(Module):
    """Cross-entropy with each target token weighted by (tf · idf)^strength, normalized to mean 1 over the batch's
    supervised tokens (arXiv 2609.11029). tf counts the token in its own sequence; idf comes from the training data
    as a whole (the paper keeps a rolling buffer of 16 batches instead). Evaluation uses plain cross-entropy."""

    def __init__(self, run, settings):
        super().__init__(run, settings)
        self.weights = None

    def token_weights(self, device):
        if self.weights is None:
            idf = torch.load(self.run.plan["idf_file"], map_location="cpu", weights_only=True).float()
            # idf itself: the loss raises tf · idf to the strength once.
            self.weights = idf.clamp_min(1e-6).to(device)
        return self.weights

    def loss(self, trainer, outputs, labels, num_items_in_batch=None, loss_scale=None):
        from .. import lean
        token_loss = lean.per_token_loss(outputs, labels, self.run)  # without the full logits under lean-loss
        targets = torch.roll(labels, shifts=-1, dims=-1).reshape(-1).to(token_loss.device)
        valid = targets != -100
        if trainer.model.training and self.settings["strength"] != 0:
            # Dense on the device, without reading anything back: a batch without supervised tokens keeps weight 1.
            table = self.token_weights(token_loss.device)
            rows = labels.shape[0]
            ids = targets.clamp(0, table.numel() - 1).reshape(rows, -1)
            mask = valid.reshape(rows, -1)
            count = mask.sum().clamp_min(1)
            tf = torch.zeros(rows, table.numel(), device=token_loss.device)
            tf.scatter_add_(1, ids, mask.float())
            raw = torch.gather(tf, 1, ids) * table[ids]
            picked = torch.where(mask, raw.clamp_min(1e-12).pow(self.settings["strength"]), 0.0)
            picked = picked / (picked.sum() / count)
            if self.settings["clip"]:
                picked = torch.where(mask, picked.clamp_max(self.settings["clip"]), 0.0)
                picked = picked / (picked.sum() / count)
            weights = torch.where(valid, picked.reshape(-1), 1.0)
            token_loss = token_loss * weights
        if loss_scale is not None:
            token_loss = token_loss * loss_scale
        if num_items_in_batch is None:
            num_items_in_batch = (labels[:, 1:] != -100).sum()
        return token_loss.sum() / num_items_in_batch
