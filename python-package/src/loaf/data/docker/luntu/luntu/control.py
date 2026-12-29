"""The client of the command guard and the permission rules of Luntu's research API (CTL-2, CTL-10, RUI-5).

Luntu itself has no Docker socket and runs no commands: every system page, account change and permission check goes to
luntu-guard over its internal network, authenticated with the guard's bearer key. The guard enforces the permissions of
each account; this module only carries the calls and the small local check for Luntu's own research endpoints.
"""

from __future__ import annotations

import asyncio
import re
from contextvars import ContextVar
from pathlib import Path

from aiohttp import ClientError, ClientSession, ClientTimeout

from loaf.actor import ACTOR_HEADER

actor_token: ContextVar[str | None] = ContextVar("luntu_actor_token", default=None)


class GuardUnavailable(Exception):
    """The command guard cannot be reached or its key file cannot be read."""


class Guard:
    """The HTTP client of luntu-guard. The bearer key is read lazily, so a missing key does not stop Luntu's start."""

    def __init__(self, url: str, key_file: str | Path, timeout: float = 30.0):
        self.url = url.rstrip("/")
        self.key_file = Path(key_file)
        self.timeout = timeout
        self.key: bytes | None = None
        self.session: ClientSession | None = None

    def bearer(self) -> str:
        if self.key is None:
            try:
                key = self.key_file.read_bytes().rstrip(b"\r\n")
            except OSError as exc:
                raise GuardUnavailable(f"cannot read the guard key: {exc}") from exc
            if not key:
                raise GuardUnavailable(f"the guard key file {self.key_file} is empty")
            self.key = key
        try:
            return self.key.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise GuardUnavailable("the guard key is not text") from exc

    async def call(self, method: str, path: str, *, account: str | None = None, body=None, query: str | None = None,
                   timeout: float | None = None):
        headers = {"Authorization": f"Bearer {self.bearer()}"}
        if account is not None:
            headers["X-Loaf-Account"] = account
        if (token := actor_token.get()) is not None:
            headers[ACTOR_HEADER] = token
        target = self.url + path
        if query:
            target += ("&" if "?" in target else "?") + query
        if self.session is None or self.session.closed:
            self.session = ClientSession(timeout=ClientTimeout(total=self.timeout))
        try:
            async with self.session.request(
                    method, target, headers=headers, json=body if body is not None else None,
                    timeout=ClientTimeout(total=timeout) if timeout else None) as response:
                if response.status == 204:
                    return 204, {}
                try:
                    return response.status, await response.json(content_type=None)
                except ValueError:
                    return response.status, {"error": f"the command guard answered {response.status}"}
        except (ClientError, asyncio.TimeoutError, OSError) as exc:
            raise GuardUnavailable(f"the command guard is not reachable: {type(exc).__name__}") from exc

    async def close(self) -> None:
        if self.session is not None:
            await self.session.close()
            self.session = None


# The API paths that Luntu hands to the guard unchanged: the guard checks the account's permissions itself.
def is_guard_proxy(path: str) -> bool:
    return (path in ("/api/me", "/api/me/password", "/api/permissions", "/api/accounts")
            or path.startswith("/api/accounts/") or path.startswith("/api/system/"))


# The paths that need no research permission from the local /me check (proxies and the small UI settings).
def local_permission_exempt(path: str) -> bool:
    return path == "/api/settings" or is_guard_proxy(path)


# The permission that Luntu's own research API requires: "read" for r.view or r.all, or one permission id.
def research_permission(method: str, path: str) -> str:
    method = method.upper()
    # Hugging Face metadata for the download pickers of the Models and Datasets pages.
    if path.startswith("/api/hub/"):
        return "m.download"
    if method in ("GET", "HEAD"):
        return "read"
    if path == "/api/runs/plan":
        return "read"
    # RUI-17: publishing a checkpoint or a research model to chat.
    if path.startswith("/api/models/export") or (
            path.startswith("/api/runs/") and (path.endswith("/export") or path.endswith("/export/check"))):
        return "r.publish"
    # CTL-10: renaming or deleting models.
    if path in ("/api/models/rename", "/api/ollama/rename", "/api/ollama/delete"):
        return "m.edit"
    if path == "/api/downloads":
        return "m.download"
    # Whoever may start a job type may cancel their own job of that type: the route checks the run's type ("cancel").
    if re.fullmatch(r"/api/runs/[^/]+/cancel", path):
        return "cancel"
    # Keeping own trainings, datasets and presets is part of opening Research (r.view).
    if path == "/api/projects" or path.startswith("/api/projects/"):
        return "r.view"
    if path == "/api/presets" or path.startswith("/api/presets"):
        return "r.view"
    # CTL-10: a downloaded dataset is shared by every account like a downloaded model, so deleting it needs the
    # permission that deletes models, not the one that downloads them.
    if method == "DELETE" and path.startswith("/api/datasets/downloads:"):
        return "m.edit"
    if path.startswith("/api/datasets/") and (path.endswith("/rename") or path == "/api/datasets/collection"
                                               or method == "DELETE"):
        return "r.view"
    return "r.run"


# The permission that starts (and so cancels) each job type; training and every other type need r.run.
CANCEL_PERMISSIONS = {"download": "m.download", "export": "r.publish"}


def cancel_permission(kind) -> str:
    return CANCEL_PERMISSIONS.get(kind, "r.run")


# Issue 33: the permissions that reach the research of every account, to read it and to change it.
READ_ALL, WRITE_ALL = "r.all", "r.all.write"


def reaches_all(permissions, method: str, path: str) -> bool:
    """Whether this request may use another account's item: reading needs r.all, a change also r.all.write. The
    permission of the action itself (research_permission) still applies."""
    held = set(permissions) if isinstance(permissions, (list, tuple, set)) else set()
    needed = {READ_ALL} if reads_only(method, path) else {READ_ALL, WRITE_ALL}
    return needed <= held


def reads_only(method: str, path: str) -> bool:
    """Whether a request changes nothing: reading, planning a step or checking an export name."""
    return research_permission(method, path) == "read" or path.endswith("/export/check")


# A changed preset, project or preference is in Luntu's own volume, which has its own pause.
def changes_research(method: str, path: str) -> bool:
    """Whether a request writes the volumes of models, datasets or trainings, or starts a job that does."""
    return not (reads_only(method, path) or is_guard_proxy(path)
                or path.startswith(("/api/settings", "/api/presets", "/api/projects")))


def allowed(permissions, required: str) -> bool:
    held = set(permissions) if isinstance(permissions, (list, tuple, set)) else set()
    if required == "read":
        return bool(held & {"r.view", "r.all"})
    if required == "cancel":
        return bool(held & set(CANCEL_PERMISSIONS.values()) | held & {"r.run"})
    return required in held

