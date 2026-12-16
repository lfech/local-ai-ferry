"""Start the MS-SWIFT web UI with the models of /models in its model lists.

MS-SWIFT fills the lists from its model registry. A local model joins the registered type that MS-SWIFT itself detects
for it; a model without a clear type stays out, and its path can still be typed. The options are those of swift web-ui.
"""

from pathlib import Path

from swift.model import MODEL_MAPPING, Model, ModelGroup, get_model_info_meta
from swift.ui import webui_main

STORE = Path("/models")


def register_local_models():
    for manifest in sorted(STORE.glob("*/loaf-model.json")):
        path = str(manifest.parent)
        # A model that MS-SWIFT cannot read must not keep the web UI from starting.
        try:
            model_type = get_model_info_meta(path)[1].model_type
            MODEL_MAPPING[model_type].model_groups.append(ModelGroup([Model(path, path)]))
        except Exception as exc:
            print(f"{path} is not in the model lists, type its path: {type(exc).__name__}: {exc}", flush=True)
        else:
            print(f"{path} is in the model lists as {model_type}.", flush=True)


if __name__ == "__main__":
    register_local_models()
    webui_main()
