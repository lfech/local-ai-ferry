"""Detect the MS-SWIFT model type (and, where MS-SWIFT cannot match one, the template) of every model below /models.

Prints a JSON object by model path. Uses the MS-SWIFT registry of the worker image, the way the former web UI did. A
model whose type MS-SWIFT cannot match by itself falls back to the `model_type` of its config.json when the registry
knows that name; `explicit_type` and `template` then say which arguments the training must pass.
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


def detect(path, get_model_info_meta, get_template_meta, model_mapping, template_mapping):
    entry = {"model_type": None, "explicit_type": False, "template": None, "error": None}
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
        try:
            get_template_meta(info, meta, template_type=None)
        except Exception:
            if meta.model_type in template_mapping:
                entry["template"] = meta.model_type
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
