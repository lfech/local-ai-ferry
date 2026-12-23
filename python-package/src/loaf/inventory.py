"""The chat and research models in a deployment's volumes, for the Models page of Luntu's System section (CTL-7).

Luntu's command guard runs this module in a container of its own image that mounts the model volumes read-only. It reads
Ollama's manifests, so the list is there while Ollama is stopped, and prints one JSON object.
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import time
from collections.abc import Collection

CHAT, RESEARCH, TRAINING = Path("/chat"), Path("/research"), Path("/training")
# Ollama leaves these parts of a manifest's path out of a model's name.
DEFAULT_HOSTS = ("ollama.com", "registry.ollama.ai")


def stamp(path: Path) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(path.lstat().st_mtime))


def read(path: Path) -> dict:
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return content if isinstance(content, dict) else {}


# Each manifest is HOST/NAMESPACE/NAME/TAG below one of Ollama's manifest folders and names the blobs of a model.
def chat_models(store: Path = CHAT, training: Path = TRAINING) -> list[dict]:
    found = {}
    for folder in sorted((store / "models").glob("manifests*")):
        for path in folder.glob("*/*/*/*"):
            host, namespace, name, tag = path.relative_to(folder).parts
            prefix = [part for part, usual in ((host, host in DEFAULT_HOSTS), (namespace, namespace == "library")) if not usual]
            full = "/".join([*prefix, f"{name}:{tag}"])
            manifest = read(path)
            export = name if tag == "latest" else f"{name}@{tag}"
            found[full] = {"name": full, "source": "Published from Research" if (training / "exports" / export).is_dir() else "",
                           "size": sum(layer.get("size", 0) for layer in manifest.get("layers", [])), "time": stamp(path)}
    return [found[name] for name in sorted(found)]


# loaf records where a research model came from beside its files, Luntu's downloader too.
def research_models(store: Path = RESEARCH) -> list[dict]:
    found = []
    for path in sorted([*store.glob("*"), *store.glob("hub/*")]):
        if not path.is_dir() or path.is_symlink() or path.name.startswith(".") or path == store / "hub":
            continue
        loaf, download = read(path / "loaf-model.json"), read(path / "loaf-download.json")
        source = loaf.get("source") or (f"hf.co/{download['repository']}" if download.get("repository") else "")
        found.append({"name": path.name, "path": f"/models/{path.relative_to(store)}", "source": source,
                      "size": sum(file.lstat().st_size for file in path.rglob("*") if file.is_file()),
                      "time": download.get("downloaded") or stamp(path)})
    return found


# Run this module over the model volumes of a deployment, in a container of a Luntu image without a network.
def read_volumes(image: str, namespace: str, volumes: Collection[str]) -> dict:
    mounts = [(f"{namespace}-{key}", target) for key, target in (
        ("models", CHAT), ("models-research", RESEARCH), ("models-training", TRAINING)) if f"{namespace}-{key}" in volumes]
    result = subprocess.run(
        ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt",
         "no-new-privileges:true", "--user", "1000:1000", "--workdir", "/opt/loaf",
         *(option for name, target in mounts for option in ("--volume", f"{name}:{target}:ro")),
         "--entrypoint", "python3", image, "-m", "loaf.inventory"],
        capture_output=True, text=True, check=False)
    if result.returncode:
        raise OSError((result.stderr.strip().splitlines() or ["The model volumes cannot be read."])[-1])
    return json.loads(result.stdout)


def main() -> int:
    print(json.dumps({"chat": chat_models(), "research": research_models()}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
