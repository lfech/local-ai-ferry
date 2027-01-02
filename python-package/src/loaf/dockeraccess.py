"""Say in plain words why this account cannot use Docker, and what to do about it."""

from __future__ import annotations

import grp
import os
from pathlib import Path
import pwd
import re

SOCKET = "/var/run/docker.sock"
GUIDE = "More: docs/loaf/debian.md, section Docker access."


def on_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text(encoding="utf-8").lower()
    except OSError:
        return False


def new_session() -> str:
    text = ("  In this terminal:  newgrp docker    (then run the command again)\n"
            "  Everywhere else:   log out and in again; a program that was open before, such as an editor, keeps the old groups")
    if on_wsl():
        text += ("\n  On WSL:            if that is not enough, run 'wsl --shutdown' in Windows and open WSL again. "
                 "This stops everything that runs in WSL, containers too.")
    return text


def denied(path: str) -> str:
    """Docker runs, but its socket refuses this account."""
    try:
        socket_group = grp.getgrgid(os.stat(path).st_gid)
        account = pwd.getpwuid(os.geteuid())
    except (OSError, KeyError):
        return f"This account may not use Docker: access to {path} was denied.\n  {GUIDE}"
    if socket_group.gr_name != "docker":
        return (f"This account may not use Docker: {path} belongs to the group {socket_group.gr_name}, not docker.\n"
                f"  Check how Docker was installed. {GUIDE}")
    if account.pw_name in socket_group.gr_mem or account.pw_gid == socket_group.gr_gid:
        return (f"This session may not use Docker yet. {account.pw_name} is in the group docker, but the session started "
                f"before that change.\n{new_session()}")
    return (f"The account {account.pw_name} may not use Docker, because it is not in the group docker.\n"
            f"  Add it once:       sudo usermod -aG docker {account.pw_name}    (members can control the whole host)\n"
            f"{new_session()}")


def problem(error: str) -> str | None:
    """The explanation of a Docker error about its daemon, or None when the error is about something else."""
    text = error.lower()
    # Docker 28 and older name the "Docker daemon socket", later releases the "docker API".
    if "permission denied" in text and ("docker daemon" in text or "docker api" in text):
        found = re.search(r"unix://(/[^\s:]+)", error)
        return denied(found.group(1) if found else SOCKET)
    if "cannot connect to the docker daemon" in text or "failed to connect to the docker api" in text:
        return ("Docker is not running, or not at the address that the Docker client uses.\n"
                "  Start it:          sudo systemctl start docker\n"
                "  Check the address: docker context ls, and the variable DOCKER_HOST")
    return None
