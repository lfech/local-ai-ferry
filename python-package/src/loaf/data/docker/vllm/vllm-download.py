"""Download one pinned Hugging Face checkpoint for vLLM into /vllm/models/OWNER--NAME/REVISION.

loaf download vllm runs this in the vllm-download container, the only vLLM container with an outbound network.
Only safetensors weights, JSON configuration, tokenizer files and the license come along; pickled weights and
remote code never do. The checkpoint appears under its final name only when complete, and an existing complete
checkpoint is kept.
"""

import os
from pathlib import Path
import re
import shutil
import sys

from huggingface_hub import snapshot_download

MODELS = Path("/vllm/models")
PATTERNS = ["*.safetensors", "*.json", "*.txt", "*.model", "*.tiktoken", "LICENSE*"]


# The checkpoint directory of a repository and revision; vllm serve reads the same path.
def directory(repository: str, revision: str) -> Path:
    return MODELS / repository.replace("/", "--") / revision


def main() -> int:
    repository, revision = os.environ["LOAF_VLLM_MODEL"], os.environ["LOAF_VLLM_REVISION"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*", repository) \
            or not re.fullmatch(r"[0-9a-f]{40}", revision):
        print("vllm-download: expected an OWNER/NAME repository and a 40-character commit", file=sys.stderr)
        return 2

    target = directory(repository, revision)
    if (target / "config.json").is_file():
        print(f"{repository} at {revision} is already downloaded.")
        return 0

    partial = target.with_name(f".{revision}.partial")
    snapshot_download(repository, revision=revision, local_dir=partial, allow_patterns=PATTERNS)
    shutil.rmtree(partial / ".cache", ignore_errors=True)
    if not (partial / "config.json").is_file() or not any(partial.glob("*.safetensors")):
        print(f"vllm-download: {repository} at {revision} has no safetensors checkpoint", file=sys.stderr)
        return 1

    # The serving container runs as an unprivileged user and only reads the checkpoint.
    for path in (partial, *partial.rglob("*")):
        path.chmod(0o755 if path.is_dir() else 0o644)
    partial.rename(target)
    print(f"Downloaded {repository} at {revision}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
