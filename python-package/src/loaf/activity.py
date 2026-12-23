"""Luntu's activity list on the host: record what loaf changes from the command line and print the list (CTL-12)."""

from __future__ import annotations

from getpass import getuser
from pathlib import Path
import shlex
import sys
import time
from typing import Sequence

from . import luntu, store

# The type of the entries that the command line adds; Luntu's own entries carry the type of their command.
KIND = "loaf"
SHOWN = 30
# Commands that change the deployment. 'research api' and the job commands are missing because Luntu carries them out, and
# because a request body can hold a password.
RECORDED = {"run", "restart", "stop", "build", "upgrade", "download", "export", "import", "docker rm", "docker prune",
            "model import", "model download", "model rename", "model rm", "secrets encrypt", "secrets renew",
            "research export", "research measure", "research keep", "research ui-account"}


def host_account() -> str:
    try:
        return f"{getuser()} (host)"
    except (KeyError, OSError):
        return "host"


def shorten(word: str) -> str:
    """The last part of a local path, also as the value of --option=PATH; any other word stays."""
    option, given, value = word.partition("=") if word.startswith("--") else ("", "", word)
    return option + given + (Path(value).name or value) if value.startswith(("/", "./", "../", "~")) else word


def title(arguments: Sequence[str]) -> str:
    """The command as typed, without the options that only select this deployment. Everybody who may see the activity list
    reads it, so a local path shows only its last part."""
    words, rest = ["loaf"], iter(map(str, arguments))
    for word in rest:
        name, given, _ = word.partition("=")
        if name not in ("--project-dir", "--config-dir", "--namespace", "--system"):
            words.append(shorten(word))
        elif not given and name != "--system":
            next(rest, None)
    return shlex.join(words)


class Journal:
    """One command of the command line. It is written after the command ended, and only when it did something: a declined
    question or a refused option leaves no entry."""

    def __init__(self) -> None:
        self.target: tuple[Path, str] | None = None
        self.title = ""
        self.docker: list[str] = []
        self.error: str | None = None
        self.started: str | None = None
        self.clock = 0.0
        self.verbose = 0

    def begin(self, project: Path, namespace: str, title: str, *, verbose: int = 0) -> None:
        self.target, self.title, self.verbose = (project, namespace), title, verbose
        self.started, self.clock = store.now(), time.monotonic()

    def write(self, code: int) -> None:
        """Add the entry. A failure is a note, because the command itself has already ended."""
        if self.target is None or (code and self.error is None):
            return
        project, namespace = self.target
        lines = [*(self.docker or ["no Docker command"]), f"error: {self.error}" if code else "ok"]
        try:
            # The command may have removed the volume or the image; a helper container would create the volume again.
            if not luntu.volume_exists(project, namespace) or not luntu.image_exists(namespace, project):
                return
            luntu.remote(project, namespace).add_command(
                host_account(), KIND, {}, self.title, self.docker, "failed" if code else "done",
                self.error if code else f"done in {round(time.monotonic() - self.clock)} s", log="\n".join(lines),
                started=self.started)
        except (luntu.LuntuError, store.StoreError, OSError) as exc:
            print("Note: Luntu's activity list does not show this command." + (f" {exc}" if self.verbose else ""), file=sys.stderr)


def _detail(event: dict) -> str:
    values = (f"{key}={','.join(value) if isinstance(value, list) else value}" for key, value in event["detail"].items())
    return " ".join([event["kind"], *values])


def rows(project: Path, namespace: str) -> list[dict]:
    """The newest commands and audit events of Luntu and of the command line, newest first."""
    database = luntu.remote(project, namespace)
    commands = [{"time": entry["time"], "account": entry["account"], "status": entry["status"], "text": entry["title"],
                 "result": entry["result"] if entry["status"] in ("failed", "refused") else None, "docker": entry["docker"]}
                for entry in database.commands(SHOWN)]
    names = {account["id"]: account["name"] for account in database.accounts()}
    events = [{"time": event["time"], "status": "",
               "account": event.get("account_name") or names.get(event["account"], event["account"] or ""),
               "text": _detail(event), "result": None, "docker": []} for event in database.audit_events(SHOWN)]
    return sorted([*commands, *events], key=lambda row: row["time"], reverse=True)[:SHOWN]


def recorded(mode: str, words: Sequence[str]) -> bool:
    """Whether this command changes the deployment. 'research ui-account' without a name only lists the accounts."""
    name = " ".join((mode, words[0])) if words and mode in ("docker", "model", "research", "secrets") else mode
    return name in RECORDED and list(words) != ["ui-account"]
