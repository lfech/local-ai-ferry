"""Run the pinned Open Terminal API with a wall-time limit for tool commands.

With LOAF_TERMINAL_USER, the runner names the image's own account after the Open WebUI account, lets it run the
APT tools with sudo and serves the API, and so every command, as that user. Without it, everything runs as root.
"""

import asyncio
import os
from pathlib import Path
import pwd
import re
import subprocess

import uvicorn
from open_terminal import config


# The image's fixed unprivileged UID is renamed to the requested account.
# The image's own unprivileged account, which takes the account's name.
ACCOUNT_UID = 1000
ACCOUNT_NAME = re.compile(r"[a-z_][a-z0-9_-]{0,31}")

# Only APT needs root through sudo; everything else stays as the account user (TRM-5).
SUDO_COMMANDS = ("/usr/bin/apt", "/usr/bin/apt-get", "/usr/bin/apt-cache", "/usr/bin/dpkg")
SUDOERS = Path("/etc/sudoers.d/loaf-terminal-user")
HOMES = (Path("/home/user"), Path("/home/chat"))


# Open Terminal's runners stop a command with kill(), a coroutine in the pinned release; 0.17 returned nothing.
async def kill(process, force=False):
    stopped = process.kill(force=True) if force else process.kill()
    if asyncio.iscoroutine(stopped):
        await stopped


# Kill a tool command after the wall-time limit, escalating if it ignores SIGTERM.
async def limit_runtime(process, seconds):
    try:
        await asyncio.wait_for(process.wait(), timeout=seconds)
    except asyncio.TimeoutError:
        await kill(process)

        try:
            await asyncio.wait_for(process.wait(), timeout=3)
        except asyncio.TimeoutError:
            await kill(process, force=True)


# Wrap Open Terminal's runner factory so every command gets a timeout.
def build_app(seconds):

    # Initialize Open Terminal in isolated mode before importing its app.
    config.init(isolated=True)
    from open_terminal import main

    start = main.create_runner
    timers = set()

    # Start the normal runner and keep its timer alive until the command ends.
    async def start_timed_command(*args, **kwargs):
        process = await start(*args, **kwargs)

        task = asyncio.create_task(limit_runtime(process, seconds))
        timers.add(task)
        task.add_done_callback(timers.discard)

        return process

    main.create_runner = start_timed_command

    return main.app


# Never reuse a name that belongs to another UID in the image.
def account_name(requested):
    """The requested name, unless the image already uses it for another account."""
    if not ACCOUNT_NAME.fullmatch(requested):
        requested = pwd.getpwuid(ACCOUNT_UID).pw_name

    try:
        existing = pwd.getpwnam(requested)
    except KeyError:
        return requested

    return requested if existing.pw_uid == ACCOUNT_UID else pwd.getpwuid(ACCOUNT_UID).pw_name


# Rename the image account, grant APT via sudo and fix workspace ownership; root only (TRM-5).
def prepare_account(requested):
    """Name the unprivileged account, give it the workspace folders and APT through sudo. Runs as root."""
    current = pwd.getpwuid(ACCOUNT_UID)
    name = account_name(requested)

    # Rename user and primary group together so the account name stays consistent.
    if current.pw_name != name:
        subprocess.run(["usermod", "--login", name, "--home", "/home/user", current.pw_name], check=True)
        subprocess.run(["groupmod", "--new-name", name, current.pw_name], check=False)

    # Write the sudoers rule only when it differs, preserving its restrictive mode.
    rule = f"{name} ALL=(root) NOPASSWD: {', '.join(SUDO_COMMANDS)}\n"
    if not SUDOERS.is_file() or SUDOERS.read_text(encoding="utf-8") != rule:
        SUDOERS.write_text(rule, encoding="utf-8")
        SUDOERS.chmod(0o440)

    group = pwd.getpwnam(name).pw_gid

    # Root-created homes must still be writable by the renamed account.
    for home in HOMES:
        if home.stat().st_uid != ACCOUNT_UID:
            # Folders that a root container created before keep working for the account's user.
            subprocess.run(["chown", "-R", "--no-dereference", f"{ACCOUNT_UID}:{group}", str(home)], check=True)

    return name, group


# Drop to the account before serving so tools run without root.
def drop_privileges(name, group):
    os.setgroups([])
    os.setgid(group)
    os.setuid(ACCOUNT_UID)

    os.environ.update(USER=name, LOGNAME=name, HOME="/home/user")


# Read limits from Compose and start Uvicorn with or without the account user.
if __name__ == "__main__":
    seconds = int(os.environ["OPEN_TERMINAL_COMMAND_SECONDS"])

    if requested := os.environ.get("LOAF_TERMINAL_USER"):
        drop_privileges(*prepare_account(requested))

    uvicorn.run(build_app(seconds), host="0.0.0.0", port=8000, access_log=False)
