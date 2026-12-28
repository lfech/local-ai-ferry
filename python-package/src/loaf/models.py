"""The model INI and the two model stores: chat models for Ollama and research models for MS-SWIFT.

A chat model is one GGUF file, or an exported folder of a Modelfile with every file it names, that `ollama create`
registers in the Ollama volume. A research model is a folder of
safetensors files that is copied, with loaf-model.json, into its own folder of the models-research volume.
Hugging Face entries are fetched on the host with the standard library, pinned to a full commit and checked against
the repository's own size and SHA-256 metadata. The Docker work, which only copies and registers files, runs in one
disposable container without a network.
"""

from collections.abc import Callable, Iterator, Sequence
from functools import partial
from typing import Any
from contextlib import contextmanager
from configparser import ConfigParser, Error as INIError
from dataclasses import dataclass, field, replace
import fnmatch
from hashlib import sha1, sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from time import monotonic
import urllib.error
import urllib.parse
import urllib.request

from . import assets, config, progress
from .typed import member_data, present

HUGGING_FACE = "https://huggingface.co"
MANIFEST = "loaf-model.json"
MANIFEST_FORMAT = 1
CHAT = "chat"
RESEARCH = "research"
CHAT_KEYS = {"name", "model_gguf", "revision_gguf", "path"}
RESEARCH_KEYS = {"model_safetensors", "revision_safetensors", "path"}
REVISION = re.compile(r"[0-9a-f]{40}")
# A section name is also a folder name of the research volume and the default Ollama name.
FOLDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
REPOSITORY = re.compile(r"hf\.co/([A-Za-z0-9][A-Za-z0-9._-]{0,95}/[A-Za-z0-9][A-Za-z0-9._-]{0,95})")
QUANTIZATION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
OLLAMA_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}(?::[A-Za-z0-9][A-Za-z0-9._-]{0,127})?")
# Companion GGUF files that are no model: vision projectors and multi-token-prediction draft heads.
AUXILIARY_GGUF = re.compile(r"(?:^|[-._/])(?:mmproj|mtp)(?:[-._/]|$)", re.IGNORECASE)
# The files of a research model: weights, configuration, tokenizer, chat template and license.
RESEARCH_FILES = ("*.safetensors", "*.json", "*.txt", "*.model", "*.tiktoken", "*.jinja", "LICENSE*")
CHUNK = 1024 * 1024
# The container that copies the files and registers the chat models, and its mounts.
IMPORT_SCRIPT = "/usr/local/lib/loaf/import-models.py"
IMPORT_MOUNT = "/import"
LOCAL_MOUNT = "/local"
PLAN_FILE = "plan.json"
# The definition of an exported chat model, and the files it may name next to it.
MODELFILE = "Modelfile"
MODELFILE_LIMIT = 1024 * 1024
PRIMARY_FILE = "model.gguf"
DIRECTIVE = re.compile(r"\s*(FROM|ADAPTER)(?:\s+(.*?))?\s*", re.IGNORECASE)
STORE_BLOB = re.compile(r"/ollama/models/blobs/(sha256-[0-9a-f]{64})")
EXPORT_FILE = re.compile(r"\./([A-Za-z0-9][A-Za-z0-9._-]{0,127})")


# Raised when a model list is invalid or a model cannot be downloaded or imported.
class ModelError(Exception):
    """A model cannot be selected, downloaded or imported."""


# Raised when the model INI itself is invalid, before anything is fetched.
class ModelFileError(ModelError, ValueError):
    """A model list could not be read or contains an invalid entry."""


# A chat model: one GGUF file from Hugging Face at a pinned commit, or a local GGUF file or exported folder.
@dataclass(frozen=True)
class ChatModel:
    section: str
    ollama_name: str
    repository: str = ""
    quantization: str = ""
    revision: str = ""
    path: Path | None = None

    # The model_gguf value of a Hugging Face entry.
    @property
    def source(self) -> str:
        return f"hf.co/{self.repository}:{self.quantization}"


# A research model: a safetensors snapshot from Hugging Face at a pinned commit, or a local folder.
@dataclass(frozen=True)
class ResearchModel:
    name: str
    repository: str = ""
    revision: str = ""
    path: Path | None = None

    @property
    def source(self) -> str:
        return f"hf.co/{self.repository}"


# Both stores' entries of one model INI, in file order.
@dataclass(frozen=True)
class ModelSet:
    chat: tuple[ChatModel, ...] = ()
    research: tuple[ResearchModel, ...] = ()

    # The entries that loaf download fetches, and the ones that loaf import copies from the host.
    def hugging_face(self) -> "ModelSet":
        return ModelSet(tuple(model for model in self.chat if model.path is None),
                        tuple(model for model in self.research if model.path is None))

    def local(self) -> "ModelSet":
        return ModelSet(tuple(model for model in self.chat if model.path is not None),
                        tuple(model for model in self.research if model.path is not None))

    def __bool__(self) -> bool:
        return bool(self.chat or self.research)


# --- Reading the model INI ---
# Resolve a relative path against the folder of the INI that names it.
def source_path(ini: Path, value: str) -> Path:
    path = Path(value)
    return Path(os.path.normpath(path if path.is_absolute() else ini.parent / path))


# Read a full 40-character commit (MOD-4).
def revision_value(value: str) -> str:
    if not REVISION.fullmatch(value):
        raise ValueError(f"expected a full 40-character lowercase commit, not {value!r}. Loaf never downloads an "
                         "unpinned model")
    return value


# Read hf.co/OWNER/REPO and return OWNER/REPO.
def repository_value(value: str) -> str:
    match = REPOSITORY.fullmatch(value)
    if not match:
        raise ValueError(f"expected hf.co/OWNER/REPO, not {value!r}")
    return match[1]


# Check that a section's keys are known and name exactly one source.
def section_source(values, keys: set[str], hugging_face: str, revision: str) -> str:
    """Return hf or path after checking the keys and that exactly one source is set."""
    if unknown := sorted(set(values) - keys):
        raise ValueError(f"unknown key {', '.join(unknown)}. Use {', '.join(sorted(keys))}")
    hf = {hugging_face, revision} & set(values)
    if hf and "path" in values:
        raise ValueError(f"set either {hugging_face} with {revision}, or path, not both")
    if not hf and "path" not in values:
        raise ValueError(f"set {hugging_face} with {revision}, or path")
    if hf and {hugging_face, revision} - set(values):
        raise ValueError(f"{hugging_face} and {revision} belong together")
    return "hf" if hf else "path"


# The Ollama name of a chat model, for models.ini and for the research commands alike: what Ollama accepts,
# normalized to lowercase, with the tag latest when none is given.
def chat_name(value: str, what: str = "chat model name") -> str:
    if not OLLAMA_NAME.fullmatch(value):
        raise ValueError(f"{what}: invalid Ollama name {value!r}: use letters, digits, dots, hyphens and "
                         "underscores, with an optional :tag")
    value = value.lower()
    return value if ":" in value else f"{value}:latest"


# Read one [models.chat.<name>] section (MOD-2, MOD-4).
def chat_entry(ini: Path, name: str, values) -> ChatModel:
    if not FOLDER.fullmatch(name):
        raise ValueError(f"the name {name!r} must start with a letter or digit and use only letters, digits, "
                         "dots, underscores and hyphens, at most 96 characters")
    source = section_source(values, CHAT_KEYS, "model_gguf", "revision_gguf")
    ollama = chat_name(values.get("name", name), "name")
    if source == "path":
        path = source_path(ini, values["path"])
        if path.is_dir() and not (path / MODELFILE).is_file():
            raise ValueError(f"path {path} is a folder without a {MODELFILE}: a chat model is a .gguf file or an "
                             "exported model folder")
        return ChatModel(name, ollama, path=path)
    repository, _, quantization = values["model_gguf"].partition(":")
    try:
        repository = repository_value(repository)
        if not QUANTIZATION.fullmatch(quantization):
            raise ValueError("model_gguf needs a quantization: hf.co/OWNER/REPO:QUANTIZATION")
        return ChatModel(name, ollama, repository, quantization, revision_value(values["revision_gguf"]))
    except ValueError as exc:
        raise ValueError(f"model_gguf or revision_gguf: {exc}") from exc


# The chat model that a source names before its commit is looked up.
def source_model(source: str, name: str | None = None) -> ChatModel:
    repository, _, quantization = source.strip().partition(":")
    try:
        repository = repository_value(repository if "hf.co/" in repository else f"hf.co/{repository}")
    except ValueError as exc:
        raise ModelError(str(exc)) from exc
    if not QUANTIZATION.fullmatch(quantization):
        raise ModelError("Name the model as OWNER/REPO:QUANTIZATION, such as ibm-granite/granite-4.0-h-350m-GGUF:Q4_K_M.")
    short = re.sub(r"-gguf$", "", repository.rpartition("/")[2], flags=re.IGNORECASE)
    try:
        ollama = chat_name(name or f"{short}:{quantization}")
    except ValueError as exc:
        raise ModelError(str(exc)) from exc
    return ChatModel(section_name(ollama), ollama, repository, quantization)


# Pin a chat model to the repository's current commit.
def with_revision(model: ChatModel) -> ChatModel:
    if model.revision:
        return model
    url = f"{HUGGING_FACE}/api/models/{model.repository}"
    try:
        with open_url(url) as response:
            revision = revision_value(json.load(response)["sha"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise fetch_error(url, exc) from exc
    return replace(model, revision=revision)


# The chat model that a source names without a commit: the repository's current one is looked up and pinned.
def hugging_face_model(source: str, name: str | None = None) -> ChatModel:
    return with_revision(source_model(source, name))


# Read one [models.research.<name>] section (MOD-3, MOD-4).
def research_entry(ini: Path, name: str, values) -> ResearchModel:
    if not FOLDER.fullmatch(name):
        raise ValueError(f"the name {name!r} is the model's folder and must start with a letter or digit and use "
                         "only letters, digits, dots, underscores and hyphens, at most 96 characters")
    source = section_source(values, RESEARCH_KEYS, "model_safetensors", "revision_safetensors")
    if source == "path":
        return ResearchModel(name, path=source_path(ini, values["path"]))
    try:
        return ResearchModel(name, repository_value(values["model_safetensors"]),
                             revision_value(values["revision_safetensors"]))
    except ValueError as exc:
        raise ValueError(f"model_safetensors or revision_safetensors: {exc}") from exc


# Validate every section of the model INI and yield its entries in file order.
def ini_entries(path: Path, source: str) -> Iterator[ChatModel | ResearchModel]:
    parser = ConfigParser(interpolation=None)
    try:
        parser.read_string(source, source=str(path))
    except INIError as exc:
        raise ModelFileError(f"Cannot parse model configuration {path}: {exc}") from exc
    if parser.defaults():
        raise ModelFileError(f"{path}: [DEFAULT] is not supported. Use [models.chat.<name>] and "
                             "[models.research.<name>].")

    for section in parser.sections():
        _, _, rest = section.partition(".")
        store, _, name = rest.partition(".")
        if not section.startswith("models.") or store not in (CHAT, RESEARCH) or not name:
            raise ModelFileError(f"{path}: invalid section [{section}]. Use [models.chat.<name>] or "
                                 "[models.research.<name>].")
        try:
            yield (chat_entry if store == CHAT else research_entry)(path, name, parser[section])
        except ValueError as exc:
            raise ModelFileError(f"{path}: [{section}] {exc}.") from exc


# Every entry of a model INI, in file order.
def file_entries(path: Path) -> list[ChatModel | ResearchModel]:
    try:
        source = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ModelFileError(f"Cannot read model list {path}: no such file.") from None
    except (OSError, UnicodeError) as exc:
        raise ModelFileError(f"Cannot read model list {path}: {exc}") from exc
    return list(ini_entries(path, source))


# Read the model INI and reject duplicate names (MOD-7).
def read(path: Path) -> ModelSet:
    """Read the selected model INI: the chat models and research models, each in file order."""
    if path.suffix.lower() != ".ini":
        raise ModelFileError(f"{path}: use a model INI file with [models.chat.<name>] and "
                             "[models.research.<name>] sections.")

    chat: dict[str, ChatModel] = {}
    research: dict[str, ResearchModel] = {}
    for entry in file_entries(path):
        if isinstance(entry, ChatModel):
            if entry.ollama_name.lower() in chat:
                raise ModelFileError(f"{path}: [models.chat.{entry.section}] duplicate Ollama name {entry.ollama_name}.")
            chat[entry.ollama_name.lower()] = entry
        else:
            if entry.name.lower() in research:
                raise ModelFileError(f"{path}: [models.research.{entry.name}] duplicate research model name.")
            research[entry.name.lower()] = entry
    if not chat and not research:
        raise ModelFileError(f"{path}: no models selected; add a [models.chat.<name>] or [models.research.<name>] "
                             "section.")

    return ModelSet(tuple(chat.values()), tuple(research.values()))


# --- Hugging Face ---
# One file of a repository at a commit: its size, and its LFS SHA-256 or its git blob id.
@dataclass(frozen=True)
class RepoFile:
    size: int
    sha256: str = ""
    git_oid: str = ""


# Open an HTTPS address. Tests replace this one function.
def open_url(url: str):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "loaf"}), timeout=60)


# Explain an HTTP failure of Hugging Face in terms of the entry.
def fetch_error(url: str, exc: Exception) -> ModelError:
    if isinstance(exc, urllib.error.HTTPError):
        hint = {401: "it is private or gated, which loaf does not support",
                403: "it is private or gated, which loaf does not support",
                404: "the repository or the commit does not exist"}.get(exc.code, f"HTTP {exc.code}")
        return ModelError(f"Cannot fetch {url}: {hint}.")
    return ModelError(f"Cannot fetch {url}: {exc}. Run this command on a host with internet access.")


# The files of a repository at a commit, following the paginated tree listing.
def repository_files(repository: str, revision: str) -> dict[str, RepoFile]:
    url = f"{HUGGING_FACE}/api/models/{repository}/tree/{revision}?recursive=true"
    files: dict[str, RepoFile] = {}
    while url:
        try:
            with open_url(url) as response:
                entries = json.load(response)
                link = response.headers.get("Link", "") if response.headers is not None else ""
        except (OSError, ValueError) as exc:
            raise fetch_error(url, exc) from exc
        for entry in entries:
            if entry.get("type") != "file":
                continue
            lfs = entry.get("lfs") or {}
            files[entry["path"]] = RepoFile(int(lfs.get("size", entry["size"])), lfs.get("oid", ""), entry.get("oid", ""))
        match = re.search(r'<([^>]+)>;\s*rel="next"', link)
        url = match[1] if match else ""
    return files


# Whether a GGUF file is a companion of a model rather than the model itself (a projector or draft head).
def auxiliary_gguf(name: str) -> bool:
    return AUXILIARY_GGUF.search(name) is not None


# The one GGUF file of a quantization. Projectors and draft heads are no models, and split files are refused.
def gguf_file(files: Sequence[str], quantization: str) -> str:
    """Return the single .gguf file whose name ends in the quantization, ignoring case.

    A repository that offers a quantization both whole and split into shards has the whole file chosen.
    """
    ending = re.compile(rf"(?:.*[-._/])?{re.escape(quantization)}\.gguf", re.IGNORECASE)
    shards = re.compile(rf"(?:.*[-._/])?{re.escape(quantization)}-[0-9]+-of-[0-9]+\.gguf", re.IGNORECASE)
    main = [name for name in files if not auxiliary_gguf(name)]
    matches = sorted(name for name in main if ending.fullmatch(name))
    if not matches and (split := sorted(name for name in main if shards.fullmatch(name))):
        raise ModelError(f"The quantization {quantization} exists only split into several files ({split[0]} ...). "
                         "Loaf imports single GGUF files; choose another quantization or merge the file.")
    if len(matches) != 1:
        found = ", ".join(matches) if matches else "none"
        raise ModelError(f"Expected one GGUF file of the quantization {quantization}, found {found}.")
    return matches[0]


# --- Fetching ---
# Print a download's latest progress line every two seconds; a step that shows progress displays the last one.
class Report:
    def __init__(self, label: str, total: int) -> None:
        self.label, self.total = label, total
        self.started = self.printed = monotonic()
        self.received = 0

    def advance(self, count: int) -> None:
        self.received += count
        now = monotonic()
        if now - self.printed >= 2 or self.received == self.total:
            self.printed = now
            rate = self.received / max(now - self.started, 1e-6)
            left = (self.total - self.received) / rate if rate else 0
            percent = 100 * self.received // self.total if self.total else 100
            print(f"{self.label}: {percent}% {progress.format_bytes(self.received)}/"
                  f"{progress.format_bytes(self.total)} {progress.format_bytes(rate)}/s {left:.0f}s", flush=True)


# Download one file and refuse it unless its size and its published checksum match (MOD-5).
def fetch(repository: str, revision: str, name: str, info: RepoFile, target: Path, report: Report | None = None) -> str:
    """Download one file of a pinned commit, verify it and return its SHA-256."""
    url = f"{HUGGING_FACE}/{repository}/resolve/{revision}/{urllib.parse.quote(name)}"
    digest, blob, received = sha256(), sha1(b"blob %d\0" % info.size), 0
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open_url(url) as response, target.open("wb") as output:
            for block in iter(lambda: response.read(CHUNK), b""):
                received += len(block)
                if received > info.size:
                    raise ModelError(f"{url} is larger than the {info.size} bytes that Hugging Face lists.")
                digest.update(block)
                blob.update(block)
                output.write(block)
                if report:
                    report.advance(len(block))
    except (OSError, ValueError) as exc:
        raise fetch_error(url, exc) from exc
    expected = info.sha256 or ""
    if received != info.size or (expected and digest.hexdigest() != expected) \
            or (not expected and blob.hexdigest() != info.git_oid):
        raise ModelError(f"{name} does not match the size and checksum that Hugging Face lists; it was not imported.")
    return digest.hexdigest()


# A chat model ready to register: its Ollama name and a GGUF file with its checksum.
@dataclass(frozen=True)
class ChatImport:
    name: str
    file: Path
    sha256: str
    size: int
    mounted: bool = False
    section: str = ""
    # An exported folder: its Modelfile, with ./NAME for every file, and each file's size and SHA-256.
    modelfile: str = ""
    files: dict = field(default_factory=dict)
    # The Hugging Face commit of a downloaded model, when the download ran in the online worker.
    revision: str = ""


# A research model ready to copy: its folder name, files and manifest.
@dataclass(frozen=True)
class ResearchImport:
    name: str
    folder: Path
    manifest: dict
    mounted: bool = False


# Fetch a chat model's GGUF into the folder.
def download_chat(model: ChatModel, folder: Path) -> ChatImport:
    files = repository_files(model.repository, model.revision)
    name = gguf_file(list(files), model.quantization)
    target = folder / CHAT / f"{model.section}.gguf"
    if not files[name].sha256:
        raise ModelError(f"{name} of {model.repository} is not an LFS file, so Hugging Face lists no SHA-256 for it.")
    digest = fetch(model.repository, model.revision, name, files[name], target,
                   Report(model.section, files[name].size))
    return ChatImport(model.ollama_name, target, digest, files[name].size, section=model.section)


# Whether a repository file belongs to a research model.
def research_member(name: str) -> bool:
    return "/" not in name and any(fnmatch.fnmatchcase(name, pattern) for pattern in RESEARCH_FILES)


# The manifest of a research model: where it came from and every file's size and SHA-256.
def manifest_of(model: ResearchModel, files: dict[str, tuple[int, str]]) -> dict:
    origin = ({"source": model.source, "revision": model.revision} if model.path is None
              else {"source": "path", "origin": str(model.path)})
    return {"format": MANIFEST_FORMAT, "name": model.name, **origin,
            "files": {name: {"size": size, "sha256": digest} for name, (size, digest) in sorted(files.items())}}


# Refuse a snapshot that MS-SWIFT could not load at all (MOD-6).
def check_research_files(model: ResearchModel, names: Sequence[str]) -> None:
    if "config.json" not in names or not any(name.endswith(".safetensors") for name in names):
        raise ModelError(f"[models.research.{model.name}] has no config.json and *.safetensors weights; a research "
                         "model needs the Hugging Face layout.")


# Read and verify one small repository file without keeping it.
def read_repository_bytes(repository: str, revision: str, name: str, info: RepoFile) -> bytes:
    url = f"{HUGGING_FACE}/{repository}/resolve/{revision}/{urllib.parse.quote(name)}"
    try:
        with open_url(url) as response:
            data = response.read(info.size + 1)
    except (OSError, ValueError) as exc:
        raise fetch_error(url, exc) from exc
    digest, blob = sha256(data), sha1(b"blob %d\0" % info.size)
    blob.update(data)
    expected = info.sha256 or ""
    if len(data) != info.size or (expected and digest.hexdigest() != expected) \
            or (not expected and blob.hexdigest() != info.git_oid):
        raise ModelError(f"{name} does not match the size and checksum that Hugging Face lists; it was not imported.")
    return data


# The weight set of a research model: like vLLM, a model.safetensors.index.json selects the shards to load and drops
# other safetensors copies (such as a Mistral consolidated file). Without an index all root safetensors are the set.
def research_weights(repository: str, revision: str, files: dict[str, RepoFile]) -> dict[str, RepoFile]:
    index_name = "model.safetensors.index.json"
    if index_name not in files:
        return files
    data = read_repository_bytes(repository, revision, index_name, files[index_name])
    try:
        index = json.loads(data)
        weight_map = index["weight_map"]
        if not isinstance(weight_map, dict):
            raise ValueError("weight_map is not an object")
        shards = set(weight_map.values())
        if not shards or not all(isinstance(name, str) for name in shards):
            raise ValueError("weight_map needs file names")
    except (ValueError, KeyError, TypeError) as exc:
        raise ModelError(f"{index_name} of {repository} is no valid safetensors index: {exc}") from exc
    invalid = sorted(name for name in shards if not research_member(name) or not name.endswith(".safetensors"))
    if invalid:
        raise ModelError(f"{index_name} of {repository} names weight files outside the model root: {', '.join(invalid)}")
    missing = sorted(shards - set(files))
    if missing:
        raise ModelError(f"{index_name} of {repository} names missing weight files: {', '.join(missing)}")
    return {name: info for name, info in files.items() if not name.endswith(".safetensors") or name in shards}


# Fetch a research model's snapshot into the folder.
def download_research(model: ResearchModel, folder: Path) -> ResearchImport:
    files = {name: info for name, info in repository_files(model.repository, model.revision).items()
             if research_member(name)}
    check_research_files(model, list(files))
    files = research_weights(model.repository, model.revision, files)
    target = folder / RESEARCH / model.name
    report = Report(model.name, sum(info.size for info in files.values()))
    found = {name: (info.size, fetch(model.repository, model.revision, name, info, target / name, report))
             for name, info in files.items()}
    return ResearchImport(model.name, target, manifest_of(model, found))


# The SHA-256 of a regular file.
def file_digest(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ModelError(f"{path} must be a regular file, not a link or a folder.")
    digest = sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


# Docker's -v option cannot carry these characters in a host path.
def mountable(path: Path) -> Path:
    if ":" in str(path) or "," in str(path):
        raise ModelError(f"{path} contains a colon or comma, which Docker cannot mount. Rename it.")
    return path


# The FROM and ADAPTER lines of a Modelfile as (line number, keyword, value), leaving out quoted multi-line text.
def file_directives(text: str) -> Iterator[tuple[int, str, str]]:
    inside = False
    for number, line in enumerate(text.splitlines()):
        if not inside and (match := DIRECTIVE.fullmatch(line)):
            yield number, match[1].upper(), match[2] or ""
        if line.count('"""') % 2:
            inside = not inside


# Replace the value of every FROM and ADAPTER line.
def rewrite_directives(text: str, value: Callable[[str], str]) -> str:
    lines = text.splitlines()
    for number, keyword, old in file_directives(text):
        lines[number] = f"{keyword} {value(old)}"
    return "\n".join(lines) + "\n"


# Read a chat model's exported folder: its Modelfile may name only regular files of the folder, as ./NAME.
def local_chat_folder(model: ChatModel, path: Path) -> ChatImport:
    modelfile = path / MODELFILE
    if modelfile.is_symlink() or not modelfile.is_file() or modelfile.stat().st_size > MODELFILE_LIMIT:
        raise ModelError(f"{path} needs a {MODELFILE} that is a regular file below 1 MiB.")
    try:
        text = modelfile.read_text(encoding="utf-8")
    except UnicodeError as exc:
        raise ModelError(f"{modelfile} is not UTF-8 text.") from exc
    files: dict[str, dict] = {}
    for _, keyword, value in file_directives(text):
        match = EXPORT_FILE.fullmatch(value)
        if not match:
            raise ModelError(f"{modelfile}: {keyword} {value!r} must name a file of the folder as ./NAME.")
        name = match[1]
        if name not in files:
            target = path / name
            files[name] = {"sha256": file_digest(target), "size": target.stat().st_size}
            if keyword == "FROM":
                with target.open("rb") as source:
                    if source.read(4) != b"GGUF":
                        raise ModelError(f"{target} is not a GGUF file.")
    if not files or next(file_directives(text))[1] != "FROM":
        raise ModelError(f"{modelfile} must start its files with a FROM line.")
    first = files[next(iter(files))]
    return ChatImport(model.ollama_name, path, first["sha256"], first["size"], mounted=True, section=model.section,
                      modelfile=text, files=files)


# Read a chat model's local GGUF file or exported folder.
def local_chat(model: ChatModel) -> ChatImport:
    path = mountable(present(model.path))
    if path.is_dir():
        return local_chat_folder(model, path)
    if path.suffix.lower() != ".gguf":
        raise ModelError(f"[models.chat.{model.section}] path {path} must be one .gguf file or an exported model folder.")
    digest = file_digest(path)
    with path.open("rb") as source:
        if source.read(4) != b"GGUF":
            raise ModelError(f"{path} is not a GGUF file.")
    return ChatImport(model.ollama_name, path, digest, path.stat().st_size, mounted=True, section=model.section)


# Read a research model's local folder.
def local_research(model: ResearchModel) -> ResearchImport:
    path = mountable(present(model.path))
    if not path.is_dir():
        raise ModelError(f"[models.research.{model.name}] path {path} is not a folder.")
    names = sorted(entry.name for entry in path.iterdir() if research_member(entry.name))
    check_research_files(model, names)
    found = {name: ((path / name).stat().st_size, file_digest(path / name)) for name in names}
    return ResearchImport(model.name, path, manifest_of(model, found), mounted=True)


# --- Importing ---
# The disposable import container's image: the offline Ollama image, which carries the script and ollama.
def image_name(namespace: str) -> str:
    return f"loaf/ollama-offline:{config.namespace_name(namespace) or 'latest'}"


# Describe the imports as the container's plan: where each file is mounted and what it must hash to.
def import_plan(chat: Sequence[ChatImport], research: Sequence[ResearchImport], mounts: dict[Path, str],
                new_only: bool = False) -> dict:
    def where(path: Path) -> str:
        return mounts.get(path, str(path))

    def inside(folder: Path, name: str) -> str:
        return f"{where(folder)}/{name[2:]}"

    return {"chat": [{"name": item.name, "section": item.section, "path": where(item.file), "sha256": item.sha256,
                      "size": item.size, "files": item.files,
                      "modelfile": rewrite_directives(item.modelfile, partial(inside, item.file))
                      if item.files else ""}
                     for item in chat],
            "research": [{"name": item.name, "path": where(item.folder), "manifest": item.manifest}
                         for item in research],
            "new_only": new_only}


# The docker run arguments for the import container, without the network and with only the needed mounts (MOD-6).
def import_command(namespace: str, scratch: Path, chat: Sequence[ChatImport], research: Sequence[ResearchImport],
                   image: str = "", new_only: bool = False) -> tuple[list[str], dict]:
    mounts: dict[Path, str] = {}
    volumes = ["-v", f"{scratch}:{IMPORT_MOUNT}:ro", "-v", f"{namespace}-models:/ollama",
               "-v", f"{namespace}-models-research:/research-models"]
    for item in chat:
        if item.mounted:
            mounts[item.file] = f"{LOCAL_MOUNT}/{CHAT}/{len(mounts)}" + ("" if item.files else ".gguf")
            volumes += ["-v", f"{item.file}:{mounts[item.file]}:ro"]
        else:
            mounts[item.file] = f"{IMPORT_MOUNT}/{item.file.relative_to(scratch).as_posix()}"
    for source in research:
        if source.mounted:
            mounts[source.folder] = f"{LOCAL_MOUNT}/{RESEARCH}/{source.name}"
            volumes += ["-v", f"{source.folder}:{mounts[source.folder]}:ro"]
        else:
            mounts[source.folder] = f"{IMPORT_MOUNT}/{source.folder.relative_to(scratch).as_posix()}"
    # Root writes both volumes and reads the host's files; the container has no network and a read-only system.
    command = ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--user", "0:0", "--read-only",
               "--cap-drop", "ALL", "--cap-add", "DAC_OVERRIDE", "--cap-add", "CHOWN", "--tmpfs", "/tmp:rw,size=256m",
               "-e", "HOME=/tmp", *volumes, "--entrypoint", "python3", image or image_name(namespace),
               IMPORT_SCRIPT, f"{IMPORT_MOUNT}/{PLAN_FILE}"]
    return command, import_plan(chat, research, mounts, new_only)


# Copy the models into their volumes and register the chat models in Ollama.
def import_models(project: Path, namespace: str, scratch: Path, chat: Sequence[ChatImport],
                  research: Sequence[ResearchImport], *, verbose: int = 0, image: str = "",
                  new_only: bool = False, output=None) -> None:
    """Run the import container once for all prepared models; it verifies every checksum again.

    new_only refuses a model that the stores hold already, instead of registering or accepting it again. output, when
    given, receives the container's stdout and stderr instead of the caller's terminal."""
    from .transfer import ensure_compose_volume

    image = image or image_name(namespace)
    if subprocess.run(["docker", "image", "inspect", image], cwd=project, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        raise ModelError(f"The image {image} is missing. Build it with loaf build.")
    command, plan = import_command(namespace, scratch, chat, research, image, new_only)
    (scratch / PLAN_FILE).write_text(json.dumps(plan), encoding="utf-8")
    scratch.chmod(0o755)
    (scratch / PLAN_FILE).chmod(0o644)
    for key in ("models", "models-research"):
        ensure_compose_volume(project, namespace, key)
    if verbose >= 2:
        print("+ " + " ".join(command), flush=True)
    options: dict[str, Any] = {"cwd": project, "check": True}
    if output is not None:
        options.update(stdout=output, stderr=output)
    subprocess.run(command, **options)


# Everything that one download or import needs: the prepared models, built before Docker changes anything.
@dataclass
class Prepared:
    chat: list[ChatImport] = field(default_factory=list)
    research: list[ResearchImport] = field(default_factory=list)


# The online worker's code: it runs from the Luntu image with a route out, resolves unpinned commits and downloads the
# models into /out, then prints the prepared files as one JSON line. The guard itself has no route out.
REMOTE_PREPARE_SCRIPT = r"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, "/opt/loaf")
from loaf import models
try:
    request = json.loads(os.environ["LOAF_MODEL_PREPARE"])
    chats = []
    for item in request["chat"]:
        model = models.ChatModel(item["section"], item["ollama_name"], item["repository"], item["quantization"],
                                 item.get("revision", ""))
        chats.append(models.with_revision(model))
    research = [models.ResearchModel(item["name"], item["repository"], item.get("revision", ""))
                for item in request["research"]]
    prepared = models.prepare(models.ModelSet(tuple(chats), tuple(research)), Path("/out"), download=True)
    answer = {
        "chat": [{"name": item.name, "section": item.section, "file": item.file.relative_to("/out").as_posix(),
                  "sha256": item.sha256, "size": item.size, "revision": chats[index].revision}
                 for index, item in enumerate(prepared.chat)],
        "research": [{"name": item.name, "folder": item.folder.relative_to("/out").as_posix(),
                      "manifest": item.manifest} for item in prepared.research],
    }
    print("LOAF_PREPARED=" + json.dumps(answer, separators=(",", ":")), flush=True)
except Exception as exc:
    print(f"error: {exc}", flush=True)
    sys.exit(1)
"""
# Where the remote worker mounts the scratch folder.
REMOTE_TARGET = "/out"


def prepare_remote(selected: ModelSet, scratch: Path, *, image: str, network: str) -> Prepared:
    """Download the selected Hugging Face models in a disposable worker with a route out.

    The worker runs the Luntu image (which carries loaf), joins only the deployment's online network and sees only
    the scratch folder writable. The prepared files keep their paths below scratch, so the import container reads them.
    """
    request = {
        "chat": [{"section": model.section, "ollama_name": model.ollama_name, "repository": model.repository,
                  "quantization": model.quantization, "revision": model.revision} for model in selected.chat],
        "research": [{"name": model.name, "repository": model.repository, "revision": model.revision}
                     for model in selected.research],
    }
    command = ["docker", "run", "--rm", "--pull", "never", "--network", network, "--read-only", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges:true", "--user", f"{os.getuid()}:{os.getgid()}",
               "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=256m",
               "--volume", f"{scratch}:{REMOTE_TARGET}",
               "--env", "HOME=/tmp", "--env", "PYTHONDONTWRITEBYTECODE=1",
               "--env", f"LOAF_MODEL_PREPARE={json.dumps(request, separators=(',', ':'))}",
               "--workdir", "/opt/loaf", "--entrypoint", "python3", image, "-c", REMOTE_PREPARE_SCRIPT]
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise ModelError(f"Cannot start the online download worker: {exc}") from exc
    if result.returncode:
        lines = [line.strip() for line in (result.stdout + "\n" + result.stderr).splitlines() if line.strip()]
        detail = next((line.removeprefix("error: ") for line in reversed(lines) if line.startswith("error: ")),
                      lines[-1] if lines else f"the worker exited with {result.returncode}")
        raise ModelError(detail[:400])
    payload = next((line[len("LOAF_PREPARED="):] for line in reversed(result.stdout.splitlines())
                    if line.startswith("LOAF_PREPARED=")), None)
    if payload is None:
        raise ModelError("The online download worker printed no result.")
    try:
        answer = json.loads(payload)
        chats, research = answer["chat"], answer["research"]
    except (ValueError, KeyError, TypeError) as exc:
        raise ModelError(f"The online download worker returned an invalid result: {exc}") from exc
    if not isinstance(chats, list) or not isinstance(research, list) \
            or len(chats) != len(selected.chat) or len(research) != len(selected.research):
        raise ModelError("The online download worker returned a different model list.")
    root = scratch.resolve()
    prepared = Prepared()
    for item in chats:
        path = (root / item["file"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ModelError("The online download worker returned a file outside the scratch folder.")
        prepared.chat.append(ChatImport(item["name"], path, item["sha256"], int(item["size"]),
                                        section=item["section"], revision=item.get("revision", "")))
    for item in research:
        folder = (root / item["folder"]).resolve()
        if not folder.is_relative_to(root) or not folder.is_dir():
            raise ModelError("The online download worker returned a folder outside the scratch folder.")
        prepared.research.append(ResearchImport(item["name"], folder, item["manifest"]))
    return prepared


# Describe what a command would do for these entries.
def describe(models: ModelSet, *, download: bool) -> list[str]:
    verb = "Download" if download else "Import"
    lines = [f"{verb} chat model {model.ollama_name} from "
             + (f"{model.source} at {model.revision[:12]}" if download else str(model.path)) for model in models.chat]
    lines += [f"{verb} research model {model.name} from "
              + (f"{model.source} at {model.revision[:12]}" if download else str(model.path)) for model in models.research]
    return lines


# Prepare the entries: fetch or read every file and compute its checksum. Nothing in Docker changes here.
def prepare(models: ModelSet, scratch: Path, *, download: bool,
            step: Callable[[str, Callable[[], Any]], Any] = lambda _, work: work()) -> Prepared:
    """Fetch or read the models. step wraps each model's work so that the command can show it as a status line."""
    prepared = Prepared()
    for model in models.chat:
        label = f"Download {model.source} at {model.revision[:12]}" if download else f"Read {model.path}"
        prepared.chat.append(step(label, partial(download_chat, model, scratch) if download else partial(local_chat, model)))
    for source in models.research:
        label = f"Download {source.source} at {source.revision[:12]}" if download else f"Read {source.path}"
        prepared.research.append(step(label, partial(download_research, source, scratch) if download
                                      else partial(local_research, source)))
    return prepared


# A scratch folder on the disk that has room for GGUF files.
def scratch_folder() -> TemporaryDirectory:
    return TemporaryDirectory(prefix="loaf-models-", dir=assets.disk_temp_dir())


# --- One model at a time: loaf model import and loaf model export ---
# Describe a new path entry of the model INI for a local GGUF file or Hugging Face folder (MOD-5).
def new_entry(ini: Path, name: str, path: Path) -> tuple[ModelSet, str]:
    """The model set holding the one new entry, and the INI text that adds it.

    A GGUF file or a folder with a Modelfile is a chat model, any other folder a research model. An existing entry of the same name is never replaced,
    and no entry of the INI is changed.
    """
    if any(ord(char) < 32 or ord(char) == 127 for char in str(path)) or str(path) != str(path).strip():
        raise ModelFileError(f"{path!r} has control characters or leading or trailing whitespace, which a models.ini "
                             "path cannot hold. Rename the file or folder.")
    entry: Any
    old: Any
    try:
        if path.is_file() or (path / MODELFILE).is_file():
            entry = chat_entry(ini, name, {"path": str(path)})
            store, models = CHAT, ModelSet(chat=(entry,))
        elif path.is_dir():
            entry = research_entry(ini, name, {"path": str(path)})
            store, models = RESEARCH, ModelSet(research=(entry,))
        else:
            raise ModelFileError(f"{path} is neither a GGUF file, a model folder with a Modelfile nor a folder in Hugging Face layout.")
    except ValueError as exc:
        if isinstance(exc, ModelFileError):
            raise
        raise ModelFileError(f"--as {name}: {exc}.") from exc

    for old in file_entries(ini):
        if isinstance(old, ChatModel) == (store == CHAT) and (
                (old.section.lower() == name.lower() or old.ollama_name == entry.ollama_name) if store == CHAT
                else old.name.lower() == name.lower()):
            raise ModelFileError(f"{ini} has [models.{store}.{old.section if store == CHAT else old.name}] already. "
                                 "Choose another name with --as; loaf never changes an existing entry.")
    # An update of loaf replaces its packaged list, so an entry there would be lost.
    if ini.parent == assets.config_dir():
        raise ModelFileError(f"{ini} is loaf's packaged model list. Create the list of this deployment with "
                             "'loaf setup config', or select another one with --models-file.")
    if not os.access(ini, os.W_OK):
        raise ModelFileError(f"{ini} is not writable, so the entry cannot be added. Select another list with --models-file.")

    return models, f"[models.{store}.{name}]\npath = {path}\n"


# Append the entry that new_entry made to the model list, after a blank line, and read the file back.
def add_entry(ini: Path, section: str, entry: ChatModel | ResearchModel) -> None:
    """Append the section to the model list ini, then parse the file again: exactly one entry must be new and carry the
    entry's path. Otherwise the file is restored to its earlier bytes and the import is refused."""
    original = ini.read_bytes()
    text = original.decode("utf-8-sig")
    with ini.open("a", encoding="utf-8") as output:
        output.write(("" if not text or text.endswith("\n\n") else "\n" if text.endswith("\n") else "\n\n") + section)
    try:
        before = list(ini_entries(ini, text))
        after = list(ini_entries(ini, ini.read_text(encoding="utf-8-sig")))
        added = after[len(before):]
        ok = (len(after) == len(before) + 1 and after[:len(before)] == before and added[0].path == entry.path
              and type(added[0]) is type(entry))
    except (ModelFileError, OSError, UnicodeError):
        ok = False
    if not ok:
        ini.write_bytes(original)
        raise ModelFileError(f"{ini} did not read back with exactly the new entry for {entry.path}; it was "
                             "restored and nothing was added.")


# Ollama writes a model's definition on request and keeps every file of the model as a blob. A throwaway Ollama of the
# offline image reads the model store read-only and sends the definition and the blobs that it names as one tar,
# without a network.
EXPORT_CHAT_SCRIPT = r"""
set -euo pipefail
export HOME=/tmp OLLAMA_HOST=127.0.0.1:11434 OLLAMA_MODELS=/ollama/models OLLAMA_NO_CLOUD=1 OLLAMA_NOPRUNE=1
ollama serve >/tmp/ollama.log 2>&1 &
server=$!
cleanup() {
    kill "$server" 2>/dev/null || true
    wait "$server" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
if ! timeout 60 bash -c 'until ollama list >/dev/null 2>&1; do sleep 0.25; done'; then
    tail -20 /tmp/ollama.log >&2
    exit 1
fi
mkdir /tmp/definition
if ! timeout 60 ollama show --modelfile -- "$1" > /tmp/definition/Modelfile; then
    echo "Ollama has no model $1." >&2
    exit 1
fi
mapfile -t blobs < <(grep -oE '^(FROM|ADAPTER) /ollama/models/blobs/sha256-[0-9a-f]{64}$' /tmp/definition/Modelfile \
    | sed 's|.*/||' | sort -u)
if (( ${#blobs[@]} == 0 )); then
    echo "The definition of $1 names no file of the model store." >&2
    exit 1
fi
tar -cf - -C /tmp/definition Modelfile -C /ollama/models/blobs "${blobs[@]}"
"""

# Keep the saved definition that 'loaf run offline' replays: replace it atomically, from standard input.
SAVE_MODELFILE_SCRIPT = """\
set -eu
destination=/ollama/config/$1.model
mkdir -p -- "$(dirname -- "$destination")"
temporary=$(mktemp "$destination.tmp.XXXXXX")
trap 'rm -f -- "$temporary"' EXIT
cat > "$temporary"
mv -fT -- "$temporary" "$destination"
trap - EXIT
"""


# The docker run prefix of a disposable export container: no network, a read-only system, one volume.
def export_container(namespace: str, volume: str, target: str, *, writable: bool = False) -> list[str]:
    mount = f"type=volume,source={namespace}-{volume},target={target},volume-nocopy" + ("" if writable else ",readonly")
    # Docker's log would keep a copy of everything that the container prints, such as a whole model.
    return ["docker", "run", "--rm", "--pull", "never", "--log-driver", "none", "--network", "none", "--read-only", "--tmpfs", "/tmp",
            *(("-i",) if writable else ()), "--mount", mount]


# Whether the models-research volume holds a model of this name.
def research_stored(project: Path, namespace: str, name: str) -> bool:
    from .transfer import existing_volume

    if existing_volume(project, f"{namespace}-models-research") is None:
        return False
    command = [*export_container(namespace, "models-research", "/research-models"), "--entrypoint", "test",
               image_name(namespace), "-f", f"/research-models/{name}/{MANIFEST}"]
    return subprocess.run(command, cwd=project, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


# What a model export names: a chat model of Ollama or a research model folder.
@dataclass(frozen=True)
class ExportChoice:
    store: str
    name: str


# The models.ini section name for an exported model: its repository part without the tag, in the FOLDER rule.
def section_name(ollama_name: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", ollama_name.partition(":")[0]).lstrip("._-")[:96]
    return name or "model"


# Decide which model NAME means.
def export_choice(ini: Path | None, name: str, project: Path, namespace: str) -> ExportChoice:
    """A chat model of the model list (by section or Ollama name), a research model of the list, else a research
    folder in the volume, else an Ollama model such as a chat export of a checkpoint."""
    listed = read(ini) if ini is not None and ini.is_file() else ModelSet()
    chat = [model for model in listed.chat if name.lower() == model.section.lower()
            or name.lower() == model.ollama_name or f"{name.lower()}:latest" == model.ollama_name]
    research = [model for model in listed.research if name.lower() == model.name.lower()]
    if chat and research:
        raise ModelError(f"{name} names a chat and a research model of {ini}. Rename one of them.")
    if research or (not chat and FOLDER.fullmatch(name) and research_stored(project, namespace, name)):
        return ExportChoice(RESEARCH, research[0].name if research else name)
    if chat:
        return ExportChoice(CHAT, chat[0].ollama_name)
    try:
        return ExportChoice(CHAT, chat_name(name))
    except ValueError as exc:
        raise ModelError(f"{name} is neither a model of {ini} nor an Ollama model name: {exc}") from exc


# Refuse a destination that already holds something, before any Docker work.
def empty_destination(path: Path) -> None:
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise ModelError(f"{path} is not a folder.")
    if path.is_dir() and any(path.iterdir()):
        raise ModelError(f"{path} is not empty. Choose a new or empty folder with --to.")


# Create the destination folder owner-only and remove what a failed export wrote, and the folder if it is new.
@contextmanager
def new_files(destination: Path) -> Iterator[list[Path]]:
    created = not destination.exists()
    destination.mkdir(parents=True, exist_ok=True)
    destination.chmod(0o700)
    written: list[Path] = []
    try:
        yield written
    except BaseException:
        for file in written:
            file.unlink(missing_ok=True)
        if created:
            destination.rmdir()
        raise


# Create a new owner-only file for writing; an existing file is never replaced.
def create_file(target: Path, written: list[Path]):
    written.append(target)
    return os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600), "wb")


# Write one regular member of a tar stream to a new file.
def copy_member(received: tarfile.TarFile, member: tarfile.TarInfo, target: Path, written: list[Path]) -> None:
    if not member.isreg():
        raise ModelError(f"The model store sent {member.name!r}, which is not a plain file.")
    with member_data(received, member) as source, create_file(target, written) as output:
        for block in iter(lambda: source.read(CHUNK), b""):
            output.write(block)


# The Modelfile of an exported chat model: every file that the store's definition names becomes ./NAME.
def exported_modelfile(text: str) -> tuple[str, dict[str, str]]:
    """Return the definition with relative file names and the file name of each store blob. The first file is
    model.gguf; further files keep the name of their blob."""
    names: dict[str, str] = {}

    def relative(value: str) -> str:
        match = STORE_BLOB.fullmatch(value)
        if not match:
            raise ModelError(f"The definition names {value!r}, which is no file of the model store.")
        return "./" + names.setdefault(match[1], PRIMARY_FILE if not names else match[1])

    rewritten = rewrite_directives(text, relative)
    if not names:
        raise ModelError("The definition names no file of the model store.")
    return rewritten, names


# Copy a chat model's definition and files out of the Ollama volume, then keep its saved definition current.
def export_chat(project: Path, namespace: str, name: str, destination: Path) -> None:
    """Write destination/Modelfile and every file that it names, one after the other as the tar arrives, so that
    the copy needs the model's size once. The Modelfile uses ./NAME for each file; model.gguf is the first.

    A disposable container without a network reads the volume read-only. The saved definition that 'loaf run
    offline' replays is then written again, with the store's own paths, in a second container that mounts the
    volume to write that one file.
    """
    from .transfer import docker_stream, ensure_compose_volume

    image = image_name(namespace)
    if subprocess.run(["docker", "image", "inspect", image], cwd=project, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        raise ModelError(f"The image {image} is missing. Build it with loaf build.")
    ensure_compose_volume(project, namespace, "models")
    command = [*export_container(namespace, "models", "/ollama"), "--entrypoint", "/bin/bash", image, "-c",
               EXPORT_CHAT_SCRIPT, "loaf-export-model", name]
    with new_files(destination) as written, docker_stream(project, command, f"Read {name}") as stream, \
            tarfile.open(fileobj=stream, mode="r|") as received:
        members = iter(received)
        first = next(members, None)
        if first is None or first.name != MODELFILE or not first.isreg() or first.size > MODELFILE_LIMIT:
            raise ModelError(f"The model store sent no {MODELFILE} of {name} first.")
        original = member_data(received, first).read()
        modelfile, names = exported_modelfile(original.decode("utf-8"))
        for member in members:
            if member.name not in names:
                raise ModelError(f"The model store sent {member.name!r}, which {name} does not name.")
            copy_member(received, member, destination / names.pop(member.name), written)
        if names:
            raise ModelError(f"The model store did not send {', '.join(names)} of {name}.")
        with create_file(destination / MODELFILE, written) as output:
            output.write(modelfile.encode("utf-8"))
        with (destination / PRIMARY_FILE).open("rb") as gguf:
            if gguf.read(4) != b"GGUF":
                raise ModelError(f"{name} is not a GGUF file in the model store.")
    save = [*export_container(namespace, "models", "/ollama", writable=True), "--entrypoint", "/bin/sh", image, "-c",
            SAVE_MODELFILE_SCRIPT, "loaf-save-modelfile", name]
    subprocess.run(save, cwd=project, input=original, check=True)


# Copy a research model's folder out of the models-research volume.
def export_research(project: Path, namespace: str, name: str, destination: Path) -> None:
    """Write the model's files to destination as the tar arrives. loaf-model.json stays behind: import writes a new
    one. A failure removes what was written."""
    from .transfer import docker_stream

    image = image_name(namespace)
    command = [*export_container(namespace, "models-research", "/research-models"), "--entrypoint", "tar", image,
               "-cf", "-", "-C", "/research-models", name]
    with new_files(destination) as written, docker_stream(project, command, f"Read {name}") as stream, \
            tarfile.open(fileobj=stream, mode="r|") as received:
        for member in received:
            relative = member.name.removeprefix(f"{name}/")
            if member.isdir() and relative == name:
                continue
            if "/" in relative or member.name.startswith(("/", "..")):
                raise ModelError(f"The model store sent {member.name!r}, which is not a plain file.")
            if research_member(relative) and relative != MANIFEST:
                copy_member(received, member, destination / relative, written)
        check_research_files(ResearchModel(name), [file.name for file in written])


# Mark the models of the model list among those of the volumes, as inventory.py lists them, name every model's source and
# return the listed models that are missing.
def mark_defaults(found: dict, listed: ModelSet) -> list[str]:
    names = {model.ollama_name: model.source if model.path is None else str(model.path) for model in listed.chat}
    folders = {model.name: model.source for model in listed.research}
    for entry in found["chat"]:
        entry["default"] = entry["name"] in names
        entry["source"] = names.get(entry["name"]) or entry["source"] or "Added on this host"
    for entry in found["research"]:
        entry["default"] = entry["path"] == f"/models/{entry['name']}" and entry["name"] in folders
        entry["source"] = entry["source"] or "Added on this host"
    chat = {entry["name"] for entry in found["chat"]}
    research = {entry["name"] for entry in found["research"] if entry["default"]}
    return [*(name for name in names if name not in chat), *(name for name in folders if name not in research)]
