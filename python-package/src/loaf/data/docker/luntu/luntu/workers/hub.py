"""Hugging Face metadata for Luntu's download pickers: model and dataset search and the GGUF variants of a repository.

Input: the JSON in LOAF_LUNTU_HUB (`action`: `search`, `datasets` or `files`). Runs in a short-lived probe worker with a route out
and reads only public metadata; it downloads no model or dataset files.
"""

from dataclasses import dataclass
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://huggingface.co"
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
COMMIT = re.compile(r"[0-9a-f]{40}")
# Companion files of a repository: vision projectors and multi-token-prediction draft heads.
AUXILIARY = re.compile(r"(?:^|[-._/])(mmproj|mtp)(?:[-._/]|$)", re.IGNORECASE)
SHARD = re.compile(r"(?P<base>.+)-[0-9]+-of-[0-9]+\.gguf$", re.IGNORECASE)
QUANT_TOKEN = re.compile(r"(?i)(?:^|[-._])((?:bf16|f16|f32|f64|mxfp4|iq\d+[a-z0-9_]*|q\d+[a-z0-9_]*))$")
MAX_SEARCH = 20
# The row-count class of a dataset card, as in the tag `size_categories:10K<n<100K`.
ROWS = re.compile(r"n[<>][0-9]{1,4}[KMBT]?|[0-9]{1,4}[KMBT]?<n<[0-9]{1,4}[KMBT]?")


def fail(message):
    print(f"error: {message}", flush=True)
    sys.exit(1)


def open_url(url):
    request = urllib.request.Request(url, headers={"User-Agent": "luntu"})
    return urllib.request.urlopen(request, timeout=30)


def get_json(url, tolerated=()):
    """The JSON body and the Link header of a GET; (None, "") for an HTTP status in `tolerated`."""
    try:
        with open_url(url) as response:
            body = json.load(response)
            link = response.headers.get("Link", "") if response.headers is not None else ""
    except urllib.error.HTTPError as exc:
        if exc.code in tolerated:
            return None, ""
        hint = {401: "it is private or gated", 403: "it is private or gated",
                404: "the repository does not exist"}.get(exc.code, f"HTTP {exc.code}")
        fail(f"cannot fetch {url}: {hint}")
    except (OSError, ValueError) as exc:
        fail(f"cannot fetch {url}: {exc}")
    return body, link


def endpoint():
    return (os.environ.get("HF_ENDPOINT") or BASE).rstrip("/")


def auxiliary_role(path):
    match = AUXILIARY.search(path)
    if not match:
        return ""
    return "draft" if match[1].lower() == "mtp" else "projector"


@dataclass(frozen=True)
class MainFile:
    path: str
    size: int | None
    stem: str
    split: bool


def main_files(entries):
    """The repository's non-auxiliary GGUF files, with the stem of the quantization group of each file."""
    found = []
    for entry in entries:
        path = entry["path"]
        if auxiliary_role(path):
            continue
        basename = path.rsplit("/", 1)[-1]
        shard = SHARD.fullmatch(basename)
        stem_name = shard.group("base") if shard else basename[:-5] if basename.lower().endswith(".gguf") else basename
        folder = path[:len(path) - len(basename)]
        found.append(MainFile(path, entry.get("size"), folder + stem_name, bool(shard)))
    return found


def repo_base(repository):
    name = repository.rsplit("/", 1)[-1]
    return re.sub(r"[-_]?gguf$", "", name, flags=re.IGNORECASE)


def common_prefix(stems):
    if not stems:
        return ""
    prefix = os.path.commonprefix(stems)
    if prefix and prefix[-1] not in "-._":
        cut = max(prefix.rfind(separator) for separator in "-._")
        prefix = prefix[:cut + 1] if cut >= 0 else ""
    if prefix.endswith(("-", "_", ".")):
        body = prefix[:-1]
        last = max(body.rfind(separator) for separator in "-._")
        token = body[last + 1:]
        if QUANT_TOKEN.fullmatch("a-" + token):
            prefix = prefix[:last + 1]
    return prefix


def candidate_prefixes(repository, stems):
    base = repo_base(repository)
    prefixes = []
    for prefix in (base, repository.rsplit("/", 1)[-1]):
        for separator in ("-", "_", "."):
            if prefix and all(stem.lower().startswith((prefix + separator).lower()) for stem in stems):
                prefixes.append(prefix + separator)
                break
    prefixes.append(common_prefix(stems))
    prefixes.append("")
    return list(dict.fromkeys(prefixes))


def ending(quant):
    return re.compile(rf"(?:.*[-._/])?{re.escape(quant)}\.gguf", re.IGNORECASE)


def shards(quant):
    return re.compile(rf"(?:.*[-._/])?{re.escape(quant)}-[0-9]+-of-[0-9]+\.gguf", re.IGNORECASE)


def unique_quant(quant, files):
    """Whether the quantization uniquely selects one group of the repository; the group and split flag, or None."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", quant):
        return None
    whole = ending(quant)
    matched = sorted(path for path in files if whole.fullmatch(path))
    if len(matched) == 1:
        return matched[0], False
    if matched:
        return None
    group = shards(quant)
    matched = sorted(path for path in files if group.fullmatch(path))
    if matched:
        return matched[0], True
    return None


def variants_from_entries(repository, entries):
    files = main_files(entries)
    paths = [item.path for item in files]
    if not files:
        return []
    groups = {}
    for item in files:
        groups.setdefault(item.stem, []).append(item)
    stems = sorted({stem.rsplit("/", 1)[-1] for stem in groups})
    for prefix in candidate_prefixes(repository, stems):
        options = {}
        for stem, items in groups.items():
            name = stem.rsplit("/", 1)[-1]
            quant = name[len(prefix):] if prefix and len(name) > len(prefix) else name if not prefix else ""
            selected = unique_quant(quant, paths) if quant else None
            if selected is None:
                options = {}
                break
            file, split = selected
            options[quant] = {"quantization": quant, "file": file, "size": None, "split": split}
        if not options or len(options) != len(groups):
            continue
        for item in files:
            for option in options.values():
                if option["file"] == item.path:
                    option["size"] = item.size
        return sorted(options.values(), key=lambda option: option["quantization"].lower())
    # No shared prefix could be stripped: offer each group by its own stem.
    options = {}
    for stem, items in groups.items():
        quant = stem.rsplit("/", 1)[-1]
        if quant in options or unique_quant(quant, paths) is None:
            continue
        file, split = unique_quant(quant, paths)
        options[quant] = {"quantization": quant, "file": file, "size": items[0].size, "split": split}
    return sorted(options.values(), key=lambda option: option["quantization"].lower())


def count(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def listing(path, parameters, expand, what):
    """One page of a Hub search with the `expand[]` fields that carry sizes. An endpoint that refuses them (a mirror
    answering 400) is asked once more without them: the sizes are then missing, the search still works."""
    url = f"{endpoint()}{path}?{urllib.parse.urlencode(parameters)}"
    entries, _ = get_json(f"{url}&{urllib.parse.urlencode([('expand[]', field) for field in expand])}", (400,))
    if entries is None:
        entries, _ = get_json(url)
    if not isinstance(entries, list):
        fail(f"Hugging Face returned no {what} list")
    return [entry for entry in entries
            if isinstance(entry, dict) and isinstance(entry.get("id"), str) and not entry.get("private")][:MAX_SEARCH]


def search(kind, query):
    # GGUF metadata describes one file of the repository, so a chat model gets its parameters only: the size of the chosen
    # quantization comes from the file list. The safetensors total is the whole download of a research model.
    meta = "gguf" if kind == "chat" else "safetensors"
    entries = listing("/api/models", {"search": query, "filter": meta, "limit": MAX_SEARCH, "sort": "downloads",
                                      "direction": -1}, ("downloads", "likes", "private", meta), "model")
    models = []
    for entry in entries:
        info = entry.get(meta) if isinstance(entry.get(meta), dict) else {}
        models.append({"id": entry["id"], "downloads": count(entry.get("downloads")), "likes": count(entry.get("likes")),
                       "parameters": count(info.get("total")),
                       "size": count(info.get("totalFileSize")) if kind == "research" else None})
    return {"models": models}


def search_datasets(query):
    entries = listing("/api/datasets", {"search": query, "limit": MAX_SEARCH, "sort": "downloads", "direction": -1},
                      ("downloads", "likes", "private", "mainSize", "tags"), "dataset")
    datasets = []
    for entry in entries:
        tags = entry.get("tags") if isinstance(entry.get("tags"), list) else []
        rows = next((tag.removeprefix("size_categories:") for tag in tags
                     if isinstance(tag, str) and tag.startswith("size_categories:")), None)
        datasets.append({"id": entry["id"], "downloads": count(entry.get("downloads")), "likes": count(entry.get("likes")),
                         "rows": rows if rows and ROWS.fullmatch(rows) else None, "size": count(entry.get("mainSize"))})
    return {"datasets": datasets}


def files(repository):
    base = endpoint()
    info, _ = get_json(f"{base}/api/models/{urllib.parse.quote(repository, safe='/')}")
    commit = info.get("sha") if isinstance(info, dict) else None
    if not isinstance(commit, str) or not COMMIT.fullmatch(commit):
        fail(f"{repository} did not resolve to a commit")
    entries = []
    url = f"{base}/api/models/{urllib.parse.quote(repository, safe='/')}/tree/{commit}?recursive=true"
    while url:
        page, link = get_json(url)
        if not isinstance(page, list):
            fail(f"Hugging Face returned no file list for {repository}")
        for entry in page:
            if not isinstance(entry, dict) or entry.get("type") != "file":
                continue
            path = entry.get("path")
            if not isinstance(path, str) or not path.lower().endswith(".gguf"):
                continue
            lfs = entry.get("lfs") or {}
            size = lfs.get("size", entry.get("size"))
            entries.append({"path": path, "size": int(size) if isinstance(size, int) else None})
        match = re.search(r'<([^>]+)>;\s*rel="next"', link)
        url = match[1] if match else ""
    return files_payload(repository, commit, entries)


def files_payload(repository, commit, entries):
    auxiliary = []
    for entry in entries:
        role = auxiliary_role(entry["path"])
        if role:
            auxiliary.append({"file": entry["path"], "role": role, "size": entry["size"]})
    auxiliary.sort(key=lambda item: (item["role"], item["file"]))
    return {"repository": repository, "commit": commit,
            "variants": variants_from_entries(repository, entries), "auxiliary": auxiliary}


def main():
    try:
        request = json.loads(os.environ["LOAF_LUNTU_HUB"])
    except (KeyError, ValueError):
        fail("LOAF_LUNTU_HUB is missing or not JSON")
    action = request.get("action") if isinstance(request, dict) else None
    if action == "search":
        kind, query = request.get("kind"), request.get("query")
        if kind not in ("chat", "research") or not isinstance(query, str) or not query.strip():
            fail("search needs kind chat or research and a query")
        answer = search(kind, query.strip())
    elif action == "datasets":
        query = request.get("query")
        if not isinstance(query, str) or not query.strip():
            fail("datasets needs a query")
        answer = search_datasets(query.strip())
    elif action == "files":
        repository, kind = request.get("repository"), request.get("kind")
        if kind not in ("chat", "research") or not isinstance(repository, str) or not REPOSITORY.fullmatch(repository):
            fail("files needs kind chat or research and owner/name")
        answer = files(repository)
    else:
        fail("action must be search, datasets or files")
    print(json.dumps(answer, separators=(",", ":")))


if __name__ == "__main__":
    main()
