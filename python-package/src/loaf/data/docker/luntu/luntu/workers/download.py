"""Download one Hugging Face model or dataset snapshot pinned to a commit, with a manifest of file hashes.

Input: the JSON in LOAF_LUNTU_DOWNLOAD (`kind`, `repository`, `revision`) and the writable folder /target. Runs in the
only worker that has a route out. It uses huggingface_hub of the worker image. Only safetensors, json, text, tokenizer
and licence files of a model are taken, never Python or pickle files; a model without config.json and safetensors
is refused before anything is downloaded.
"""

import fnmatch
import hashlib
import json
import os
import re
import shutil
import sys
import time

TARGET = "/target"
MODEL_PATTERNS = ("*.safetensors", "*.json", "*.txt", "*.model", "*.tiktoken", "*.jinja", "LICENSE*")
DATASET_PATTERNS = ("*.jsonl", "*.json", "*.parquet", "*.csv", "*.txt", "*.md", "LICENSE*")
SAFE_PART = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def fail(message):
    print(f"error: {message}", flush=True)
    sys.exit(1)


def wanted(name, kind):
    parts = name.split("/")
    if not all(SAFE_PART.fullmatch(part) for part in parts):
        return False
    patterns = MODEL_PATTERNS if kind == "model" else DATASET_PATTERNS
    return (kind != "model" or len(parts) == 1) and any(fnmatch.fnmatchcase(parts[-1], p) for p in patterns)


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# Like vLLM's loader: when model.safetensors.index.json exists, keep only the shards it names and drop other copies.
def select_research_names(names, index_data):
    index_name = "model.safetensors.index.json"
    if index_name not in names:
        return names
    try:
        weight_map = json.loads(index_data)["weight_map"]
        if not isinstance(weight_map, dict):
            raise ValueError("weight_map is not an object")
        shards = set(weight_map.values())
        if not shards or not all(isinstance(name, str) for name in shards):
            raise ValueError("weight_map needs file names")
    except (ValueError, KeyError, TypeError) as exc:
        fail(f"{index_name} is no valid safetensors index: {exc}")
    invalid = sorted(name for name in shards if not wanted(name, "model") or not name.endswith(".safetensors"))
    if invalid:
        fail(f"{index_name} names weight files outside the model root: {', '.join(invalid)}")
    missing = sorted(shards - set(names))
    if missing:
        fail(f"{index_name} names missing weight files: {', '.join(missing)}")
    return [name for name in names if not name.endswith(".safetensors") or name in shards]


def main():
    from huggingface_hub import HfApi, hf_hub_download

    request = json.loads(os.environ["LOAF_LUNTU_DOWNLOAD"])
    kind, repository, revision = request["kind"], request["repository"], request.get("revision") or "main"
    api = HfApi()
    info = (api.model_info if kind == "model" else api.dataset_info)(repository, revision=revision)
    commit = info.sha
    if not re.fullmatch(r"[0-9a-f]{40}", commit or ""):
        fail(f"{repository}@{revision} did not resolve to a commit")
    names = sorted(sibling.rfilename for sibling in info.siblings or [] if wanted(sibling.rfilename, kind))
    if kind == "model" and ("config.json" not in names or not any(n.endswith(".safetensors") for n in names)):
        fail(f"{repository}@{commit} has no config.json and safetensors weights")
    if not names:
        fail(f"{repository}@{commit} has no dataset files of an accepted type")
    sizes = {sibling.rfilename: getattr(sibling, "size", None) for sibling in info.siblings or []}
    try:
        from tqdm.auto import tqdm as base_tqdm
    except ImportError:  # only in the host tests, where huggingface_hub is mocked
        class base_tqdm:
            def __init__(self, *args, **kwargs):
                self.total, self.n = kwargs.get("total") or 0, 0
            def update(self, n=1):
                self.n += n
            def close(self):
                pass
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
    state = {"last": 0.0}

    def progress_class(base, total_bytes):
        class Progress(base_tqdm):
            def __init__(self, *args, **kwargs):
                kwargs["disable"] = True
                super().__init__(*args, **kwargs)
            def update(self, n=1):
                super().update(n)
                if total_bytes and self.total:
                    done = base + min(self.n, self.total)
                    now = time.monotonic()
                    if done >= total_bytes or now - state["last"] >= 0.5:
                        state["last"] = now
                        print(json.dumps({"download_progress": {
                            "done": done, "total": total_bytes,
                            "progress": round(min(1.0, done / total_bytes), 4)}}), flush=True)
        return Progress

    folder = repository.replace("/", "--")
    if os.path.exists(f"{TARGET}/{folder}"):
        folder = f"{folder}--{commit[:12]}"
    if os.path.exists(f"{TARGET}/{folder}"):
        print(f"{folder} is already downloaded", flush=True)
        return
    staging = f"{TARGET}/.incoming-{os.getpid()}"
    shutil.rmtree(staging, ignore_errors=True)
    files = {}
    base = 0
    try:
        prefetched = {}
        if kind == "model" and "model.safetensors.index.json" in names:
            index_path = hf_hub_download(repository, "model.safetensors.index.json", revision=commit,
                                         repo_type=kind, local_dir=staging)
            prefetched["model.safetensors.index.json"] = index_path
            with open(index_path, encoding="utf-8") as stream:
                names = select_research_names(names, stream.read())
        total_bytes = sum(sizes.get(name) or 0 for name in names)
        if any(not isinstance(sizes.get(name), int) or sizes.get(name, 0) <= 0 for name in names):
            total_bytes = 0
        print(f"{repository}@{commit}: {len(names)} files", flush=True)
        for number, name in enumerate(names, 1):
            print(f"[{number}/{len(names)}] {name}", flush=True)
            path = prefetched.get(name)
            if path is None:
                path = hf_hub_download(repository, name, revision=commit, repo_type=kind, local_dir=staging,
                                       **({"tqdm_class": progress_class(base, total_bytes)} if total_bytes else {}))
            files[name] = {"size": os.path.getsize(path), "sha256": sha256(path)}
            base += sizes.get(name) or 0
            if not total_bytes:
                print(json.dumps({"download_progress": {
                    "done": number, "total": len(names), "progress": round(number / len(names), 4)}}), flush=True)
        shutil.rmtree(f"{staging}/.cache", ignore_errors=True)
        with open(f"{staging}/loaf-download.json", "w", encoding="utf-8") as stream:
            json.dump({"format": 1, "kind": kind, "repository": repository, "revision": revision, "commit": commit,
                       "downloaded": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files": files},
                      stream, indent=2, sort_keys=True)
            stream.write("\n")
        os.rename(staging, f"{TARGET}/{folder}")
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    print(f"done: {folder}", flush=True)


if __name__ == "__main__":
    main()
