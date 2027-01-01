"""What the parts of Luntu's web app share: its settings, the runner's client, errors and small file helpers."""

import asyncio
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import re
import shutil
import tarfile
import time
from typing import Any, NoReturn
import zlib

from aiohttp import ClientError, ClientSession, ClientTimeout

from loaf.actor import ACTOR_HEADER

from . import control, files, jobs


LOG = logging.getLogger("luntu.app")
MAX_UPLOAD = 1 << 30
# A source folder with more files is listed with a count that stops here.
MAX_SOURCE_FILES = 50000
DONE_STATUSES = ("succeeded", "failed", "cancelled")
# Runs of these types have no run folder: the runner's log is their log (RUI-17 for exports).
NO_FOLDER = ("download", "prepare", "generate", "export", "evaluate", "promote")
LOG_CHUNK = 1 << 18


@dataclass
class Settings:
    state: str = "/state"
    runs: str = "/runs"
    models: str = "/models"
    datasets: str = "/datasets"
    sources: str = "/sources"
    web: str = "/opt/luntu/web"
    signing_key_file: str = "/run/secrets/research-ui-signing"
    runner_url: str = "http://luntu-runner:8090"
    runner_key_file: str = "/run/secrets/luntu-runner-key"
    guard_url: str = "http://luntu-guard:8091"
    guard_key_file: str = "/run/secrets/luntu-guard-key"
    online: bool = False
    prepare: bool = False
    # [luntu] lotse: whether a training step may run Lotse modules (LTS-1).
    lotse: bool = False
    poll_seconds: float = 2.0

    @classmethod
    def from_env(cls, env=os.environ) -> "Settings":
        return cls(state=env.get("LOAF_LUNTU_STATE", "/state"), runs=env.get("LOAF_LUNTU_RUNS", "/runs"),
                   models=env.get("LOAF_LUNTU_MODELS", "/models"), datasets=env.get("LOAF_LUNTU_DATASETS", "/datasets"),
                   sources=env.get("LOAF_LUNTU_SOURCES", "/sources"),
                   web=env.get("LOAF_LUNTU_WEB", "/opt/luntu/web"),
                   signing_key_file=env.get("LOAF_LUNTU_SIGNING_KEY_FILE", "/run/secrets/research-ui-signing"),
                   runner_url=env.get("LOAF_LUNTU_RUNNER", "http://luntu-runner:8090"),
                   runner_key_file=env.get("LOAF_LUNTU_RUNNER_KEY_FILE", "/run/secrets/luntu-runner-key"),
                   guard_url=env.get("LOAF_LUNTU_GUARD", "http://luntu-guard:8091"),
                   guard_key_file=env.get("LOAF_LUNTU_GUARD_KEY_FILE", "/run/secrets/luntu-guard-key"),
                   online=env.get("LOAF_RESEARCH_UI_ONLINE") == "true",
                   prepare=env.get("LOAF_RESEARCH_UI_PREPARE") == "true",
                   lotse=env.get("LOAF_RESEARCH_UI_LOTSE") == "true")


class RunnerUnavailable(Exception):
    pass


class Runner:
    """The HTTP client of the runner; every call carries the bearer key."""

    def __init__(self, url: str, key: str):
        self.url = url.rstrip("/")
        self.session = ClientSession(headers={"Authorization": f"Bearer {key}"}, timeout=ClientTimeout(total=30))

    async def call(self, method: str, path: str, body=None, timeout: float | None = None):
        headers = {}
        token = control.actor_token.get()
        if token is not None:
            headers[ACTOR_HEADER] = token
        options: dict[str, Any] = {"timeout": ClientTimeout(total=timeout)} if timeout else {}
        try:
            async with self.session.request(method, self.url + path, json=body, headers=headers, **options) as response:
                try:
                    return response.status, await response.json(content_type=None)
                except ValueError:
                    return response.status, {"error": f"the runner answered {response.status}"}
        except (ClientError, asyncio.TimeoutError, OSError) as exc:
            raise RunnerUnavailable(f"the runner is not reachable: {type(exc).__name__}") from exc

    async def close(self):
        await self.session.close()


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.status, self.extra = status, extra


def fail(message: str, status: int = 400, **extra) -> NoReturn:
    raise ApiError(message, status, **extra)


# --- HTTP ---
FORM_FIELD_LIMIT = 1024


async def form_text(part, limit: int = FORM_FIELD_LIMIT) -> str:
    """A text field of a multipart form, read in chunks and refused beyond `limit` bytes instead of held in memory."""
    data = b""
    while chunk := await part.read_chunk(4096):
        data += chunk
        if len(data) > limit:
            fail(f"the form field {part.name} is longer than {limit} bytes", 413)
    return data.decode("utf-8", "replace")


# RUI-18: the default Ollama name of a research model is its folder name, sanitized like an Ollama name.
def default_model_export_name(path: str) -> str:
    name = re.sub(r"[^a-z0-9._-]+", "-", str(path).rsplit("/", 1)[-1].lower()).strip("-._")
    return (name or "model")[:128]


def export_options(data: dict, *, allow_template: bool = True) -> dict:
    """The validated GGUF quantization and optional MS-SWIFT chat template of an export request."""
    quantization = data.get("quantization")
    if quantization is None:
        quantization = jobs.EXPORT_QUANTIZATION
    if not isinstance(quantization, str) or quantization not in jobs.EXPORT_QUANTIZATIONS:
        raise ApiError("quantization must be one of " + ", ".join(jobs.EXPORT_QUANTIZATIONS))
    template = data.get("template")
    if template is not None:
        if not isinstance(template, str):
            raise ApiError("template must be an MS-SWIFT template name")
        template = template.strip() or None
        if template is not None and not allow_template:
            raise ApiError("template applies only to training checkpoint exports")
        if template is not None and not jobs.EXPORT_TEMPLATE.fullmatch(template):
            raise ApiError("template must be an MS-SWIFT template name of letters, digits, dots, hyphens and underscores")
    return {"quantization": quantization, **({"template": template} if template else {})}


def signing_time() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def link_folder(source: Path, target: Path) -> None:
    """The files of a finished checkpoint in another run folder of the same volume, as hard links without extra space."""
    def link(one, two, *, follow_symlinks=True):
        try:
            os.link(one, two, follow_symlinks=False)
        except OSError:
            shutil.copy2(one, two, follow_symlinks=False)
    shutil.copytree(source, target, symlinks=True, copy_function=link)


def read_record(path: Path) -> dict | None:
    try:
        record = json.loads(files.read_text(path))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def extract_source_archive(archive: Path, target: Path) -> None:
    """Extract a user archive safely into `target`: only regular files and folders, no links, no absolute paths or ..;
    the total extracted size is bounded by MAX_UPLOAD and the number of files and folders by MAX_SOURCE_FILES."""
    target.mkdir(parents=True, exist_ok=False)
    total = 0
    seen: set = set()
    try:
        with tarfile.open(archive, mode="r:*") as tar:
            for member in tar:
                relative = Path(member.name)
                if relative.is_absolute() or any(part in ("..", "") for part in relative.parts):
                    raise ValueError("the archive contains an unsafe path")
                # A deep path creates its parent folders as well, so they count too.
                seen.update((relative, *relative.parents))
                if len(seen) > MAX_SOURCE_FILES:
                    raise ValueError("the archive has too many files and folders")
                if member.isdir():
                    (target / relative).mkdir(parents=True, exist_ok=True)
                    continue
                if not member.isfile():
                    raise ValueError("the archive may contain only regular files and folders")
                total += member.size
                if total > MAX_UPLOAD:
                    raise ValueError("the archive expands to more than 1 GiB")
                destination = target / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                source = tar.extractfile(member)
                if source is None:
                    raise ValueError("the archive contains an unreadable file")
                with source, open(destination, "wb") as out:
                    shutil.copyfileobj(source, out)
    # A truncated gzip stream ends with EOFError, a corrupt one with zlib.error.
    except (tarfile.TarError, zlib.error, EOFError, ValueError, OSError) as exc:
        shutil.rmtree(target, ignore_errors=True)
        raise ApiError(f"cannot extract the archive: {exc}") from exc


def real_dirs(folder: Path, pattern: re.Pattern | None = None) -> list[Path]:
    """The visible subdirectories (never links) of `folder`, sorted; an unreadable or missing folder has none."""
    try:
        return sorted(path for path in folder.iterdir()
                      if not path.is_symlink() and path.is_dir()
                      and (pattern is None or pattern.fullmatch(path.name)))
    except OSError:
        return []
