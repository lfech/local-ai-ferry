"""The model INI and the two model stores: chat models for Ollama and research models for MS-SWIFT.

A chat model is one GGUF file that `ollama create` registers in the Ollama volume. A research model is a folder of
safetensors files that is copied, with loaf-model.json, into its own folder of the research-models volume.
Hugging Face entries are fetched on the host with the standard library, pinned to a full commit and checked against
the repository's own size and SHA-256 metadata. The Docker work, which only copies and registers files, runs in one
disposable container without a network.
"""

from collections.abc import Callable, Iterator, Sequence
from configparser import ConfigParser, Error as INIError
from dataclasses import dataclass, field
import fnmatch
from hashlib import sha1, sha256
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic
import urllib.error
import urllib.parse
import urllib.request

from . import assets, config, progress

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
# The files of a research model: weights, configuration, tokenizer, chat template and license.
RESEARCH_FILES = ("*.safetensors", "*.json", "*.txt", "*.model", "*.tiktoken", "*.jinja", "LICENSE*")
CHUNK = 1024 * 1024
# The container that copies the files and registers the chat models, and its mounts.
IMPORT_SCRIPT = "/usr/local/lib/loaf/import-models.py"
IMPORT_MOUNT = "/import"
LOCAL_MOUNT = "/local"
PLAN_FILE = "plan.json"


# Raised when a model list is invalid or a model cannot be downloaded or imported.
class ModelError(Exception):
    """A model cannot be selected, downloaded or imported."""


# Raised when the model INI itself is invalid, before anything is fetched.
class ModelFileError(ModelError, ValueError):
    """A model list could not be read or contains an invalid entry."""


# A chat model: one GGUF file from Hugging Face at a pinned commit, or a local file.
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


# Read a full 40-character commit.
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


# Read one [models.chat.<name>] section.
def chat_entry(ini: Path, name: str, values) -> ChatModel:
    if not FOLDER.fullmatch(name):
        raise ValueError(f"the name {name!r} must start with a letter or digit and use only letters, digits, "
                         "dots, underscores and hyphens, at most 96 characters")
    source = section_source(values, CHAT_KEYS, "model_gguf", "revision_gguf")
    ollama = chat_name(values.get("name", name), "name")
    if source == "path":
        return ChatModel(name, ollama, path=source_path(ini, values["path"]))
    repository, _, quantization = values["model_gguf"].partition(":")
    try:
        repository = repository_value(repository)
        if not QUANTIZATION.fullmatch(quantization):
            raise ValueError("model_gguf needs a quantization: hf.co/OWNER/REPO:QUANTIZATION")
        return ChatModel(name, ollama, repository, quantization, revision_value(values["revision_gguf"]))
    except ValueError as exc:
        raise ValueError(f"model_gguf or revision_gguf: {exc}") from exc


# Read one [models.research.<name>] section.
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


# Read the model INI and reject duplicate names.
def read(path: Path) -> ModelSet:
    """Read the selected model INI: its chat models and research models, each in file order."""
    if path.suffix.lower() != ".ini":
        raise ModelFileError(f"{path}: use a model INI file with [models.chat.<name>] and "
                             "[models.research.<name>] sections.")
    try:
        source = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise ModelFileError(f"Cannot read model list {path}: {exc}") from exc

    chat: dict[str, ChatModel] = {}
    research: dict[str, ResearchModel] = {}
    for entry in ini_entries(path, source):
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


# The one GGUF file of a quantization. Vision projectors are no models, and split files are refused.
def gguf_file(files: Sequence[str], quantization: str) -> str:
    """Return the single .gguf file whose name ends in the quantization, ignoring case.

    A repository that offers a quantization both whole and split into shards has the whole file chosen.
    """
    ending = re.compile(rf"(?:.*[-._/])?{re.escape(quantization)}\.gguf", re.IGNORECASE)
    shards = re.compile(rf"(?:.*[-._/])?{re.escape(quantization)}-[0-9]+-of-[0-9]+\.gguf", re.IGNORECASE)
    matches = sorted(name for name in files if ending.fullmatch(name) and "mmproj" not in name.lower())
    if not matches and (split := sorted(name for name in files if shards.fullmatch(name))):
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


# Download one file and refuse it unless its size and its published checksum match.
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


# Refuse a snapshot that MS-SWIFT could not load at all.
def check_research_files(model: ResearchModel, names: Sequence[str]) -> None:
    if "config.json" not in names or not any(name.endswith(".safetensors") for name in names):
        raise ModelError(f"[models.research.{model.name}] has no config.json and *.safetensors weights; a research "
                         "model needs the Hugging Face layout.")


# Fetch a research model's snapshot into the folder.
def download_research(model: ResearchModel, folder: Path) -> ResearchImport:
    files = {name: info for name, info in repository_files(model.repository, model.revision).items()
             if research_member(name)}
    check_research_files(model, list(files))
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


# Read a chat model's local GGUF file.
def local_chat(model: ChatModel) -> ChatImport:
    path = mountable(model.path)
    if path.suffix.lower() != ".gguf":
        raise ModelError(f"[models.chat.{model.section}] path {path} must be one .gguf file.")
    digest = file_digest(path)
    with path.open("rb") as source:
        if source.read(4) != b"GGUF":
            raise ModelError(f"{path} is not a GGUF file.")
    return ChatImport(model.ollama_name, path, digest, path.stat().st_size, mounted=True, section=model.section)


# Read a research model's local folder.
def local_research(model: ResearchModel) -> ResearchImport:
    mountable(model.path)
    if not model.path.is_dir():
        raise ModelError(f"[models.research.{model.name}] path {model.path} is not a folder.")
    names = sorted(entry.name for entry in model.path.iterdir() if research_member(entry.name))
    check_research_files(model, names)
    found = {name: ((model.path / name).stat().st_size, file_digest(model.path / name)) for name in names}
    return ResearchImport(model.name, model.path, manifest_of(model, found), mounted=True)


# --- Importing ---
# The disposable import container's image: the offline Ollama image, which carries the script and ollama.
def image_name(namespace: str) -> str:
    return f"loaf/ollama-offline:{config.namespace_name(namespace) or 'latest'}"


# Describe the imports as the container's plan: where each file is mounted and what it must hash to.
def import_plan(chat: Sequence[ChatImport], research: Sequence[ResearchImport], mounts: dict[Path, str]) -> dict:
    def where(path: Path) -> str:
        return mounts.get(path, str(path))

    return {"chat": [{"name": item.name, "section": item.section, "path": where(item.file), "sha256": item.sha256,
                      "size": item.size}
                     for item in chat],
            "research": [{"name": item.name, "path": where(item.folder), "manifest": item.manifest}
                         for item in research]}


# The docker run arguments for the import container, without the network and with only the needed mounts.
def import_command(namespace: str, scratch: Path, chat: Sequence[ChatImport], research: Sequence[ResearchImport],
                   image: str = "") -> tuple[list[str], dict]:
    mounts: dict[Path, str] = {}
    volumes = ["-v", f"{scratch}:{IMPORT_MOUNT}:ro", "-v", f"{namespace}-ollama:/ollama",
               "-v", f"{namespace}-research-models:/research-models"]
    for item in chat:
        if item.mounted:
            mounts[item.file] = f"{LOCAL_MOUNT}/{CHAT}/{len(mounts)}.gguf"
            volumes += ["-v", f"{item.file}:{mounts[item.file]}:ro"]
        else:
            mounts[item.file] = f"{IMPORT_MOUNT}/{item.file.relative_to(scratch).as_posix()}"
    for item in research:
        if item.mounted:
            mounts[item.folder] = f"{LOCAL_MOUNT}/{RESEARCH}/{item.name}"
            volumes += ["-v", f"{item.folder}:{mounts[item.folder]}:ro"]
        else:
            mounts[item.folder] = f"{IMPORT_MOUNT}/{item.folder.relative_to(scratch).as_posix()}"
    # Root writes both volumes and reads the host's files; the container has no network and a read-only system.
    command = ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--user", "0:0", "--read-only",
               "--cap-drop", "ALL", "--cap-add", "DAC_OVERRIDE", "--tmpfs", "/tmp:rw,size=256m",
               "-e", "HOME=/tmp", *volumes, "--entrypoint", "python3", image or image_name(namespace),
               IMPORT_SCRIPT, f"{IMPORT_MOUNT}/{PLAN_FILE}"]
    return command, import_plan(chat, research, mounts)


# Copy the models into their volumes and register the chat models in Ollama.
def import_models(project: Path, namespace: str, scratch: Path, chat: Sequence[ChatImport],
                  research: Sequence[ResearchImport], *, verbose: int = 0, image: str = "") -> None:
    """Run the import container once for all prepared models; it verifies every checksum again."""
    from .transfer import ensure_compose_volume

    image = image or image_name(namespace)
    if subprocess.run(["docker", "image", "inspect", image], cwd=project, stdout=subprocess.DEVNULL,
                      stderr=subprocess.DEVNULL).returncode:
        raise ModelError(f"The image {image} is missing. Build it with loaf build.")
    command, plan = import_command(namespace, scratch, chat, research, image)
    (scratch / PLAN_FILE).write_text(json.dumps(plan), encoding="utf-8")
    scratch.chmod(0o755)
    (scratch / PLAN_FILE).chmod(0o644)
    for key in ("ollama", "research-models"):
        ensure_compose_volume(project, namespace, key)
    if verbose >= 2:
        print("+ " + " ".join(command), flush=True)
    subprocess.run(command, cwd=project, check=True)


# Everything that one download or import needs: the prepared models, built before Docker changes anything.
@dataclass
class Prepared:
    chat: list[ChatImport] = field(default_factory=list)
    research: list[ResearchImport] = field(default_factory=list)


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
            step: Callable[[str, Callable[[], object]], object] = lambda _, work: work()) -> Prepared:
    """Fetch or read the models. step wraps each model's work so that the command can show it as a status line."""
    prepared = Prepared()
    for model in models.chat:
        label = f"Download {model.source} at {model.revision[:12]}" if download else f"Read {model.path}"
        prepared.chat.append(step(label, (lambda model=model: download_chat(model, scratch)) if download
                                  else (lambda model=model: local_chat(model))))
    for model in models.research:
        label = f"Download {model.source} at {model.revision[:12]}" if download else f"Read {model.path}"
        prepared.research.append(step(label, (lambda model=model: download_research(model, scratch)) if download
                                      else (lambda model=model: local_research(model))))
    return prepared


# A scratch folder on the disk that has room for GGUF files.
def scratch_folder() -> TemporaryDirectory:
    return TemporaryDirectory(prefix="loaf-models-", dir=assets.disk_temp_dir())
