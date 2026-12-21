"""Luntu's accounts: the permissions, the roles that bundle them and the rules for changing accounts (CTL-10, RUI-3)."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import re
import secrets
from typing import Collection, Sequence

NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
HASH = re.compile(r"scrypt\$(\d+)\$(\d+)\$(\d+)\$([A-Za-z0-9+/=]+)\$([A-Za-z0-9+/=]+)")
PASSWORD_LENGTH = range(12, 257)
# The account of the first start. Its generated password is kept as this secret until the account changes it.
FIRST_ACCOUNT = "admin"
FIRST_PASSWORD = "luntu-admin-password"


class AccountError(ValueError):
    """An account change that the rules refuse; the message is for the person who asked for it."""


@dataclass(frozen=True)
class Permission:
    id: str
    label: str
    help: str
    needs: str | None = None


GROUPS = (
    ("Research", (
        Permission("r.view", "Open Research", "See and keep own trainings, datasets and jobs"),
        Permission("r.all", "See all research", "Trainings, datasets and jobs of every account, read only"),
        Permission("r.run", "Start jobs", "Training, evaluation and dataset preparation on the GPU", "r.view"),
        Permission("r.publish", "Publish models to chat", "Export a checkpoint to Ollama", "r.view"))),
    ("System", (
        Permission("s.view", "See the system", "Every System page and the accounts, read only. Secrets stay hidden."),
        Permission("s.services", "Control services", "Start, stop and recreate", "s.view"),
        Permission("s.mode", "Switch online and offline", "", "s.view"),
        Permission("s.images", "Manage images", "Build, upgrade, pin and delete", "s.view"),
        Permission("s.config", "Change configuration", "", "s.view"))),
    ("Models", (
        Permission("m.download", "Download models", "From Hugging Face, only while online"),
        Permission("m.edit", "Rename and delete models", "Chat and research models"))),
    ("Sensitive", (
        Permission("x.volumes", "Delete volumes", "Chats, models or trainings are lost", "s.view"),
        Permission("x.secrets", "Show and renew secrets", ""),
        Permission("x.backups", "Export and restore", "Restoring replaces data", "s.view"),
        Permission("x.users", "Manage users", "Can give only permissions they have"))),
)
PERMISSIONS = {permission.id: permission for _, group in GROUPS for permission in group}
ALL = tuple(PERMISSIONS)
# In the order in which the account panel offers them; Custom is any other selection.
ROLES = (
    ("Viewer", ("r.all", "s.view"), "Sees everything, changes nothing. Secrets stay hidden."),
    ("Operator", ("s.view", "s.services", "s.mode", "s.images", "m.download", "m.edit"),
     "Keeps loaf running. Sees no research data, and secrets stay hidden."),
    ("Researcher", ("r.view", "r.run", "r.publish", "m.download"),
     "Trains, evaluates and publishes models. Does not see System."),
    ("Administrator", ALL, "Has every permission."),
)


# What loaf research ui-account gives a new account; Luntu's account panel changes it.
HOST_ROLE = "Researcher"


# The name of the role with exactly these permissions.
def role(permissions: Collection[str]) -> str:
    return next((name for name, members, _ in ROLES if set(members) == set(permissions)), "Custom")


# The permissions and roles for the account panel.
def catalog() -> dict:
    return {"groups": [{"label": label, "items": [vars(permission) for permission in group]} for label, group in GROUPS],
            "roles": [{"name": "Custom", "permissions": None, "note": "Your own selection of permissions."},
                      *({"name": name, "permissions": list(members), "note": note} for name, members, note in ROLES)]}


def check_name(name) -> str:
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise AccountError("An account name uses lower-case letters, digits, dots, hyphens and underscores, starts with a "
                           "letter or digit and has at most 64 characters.")
    return name


def check_permissions(permissions) -> list[str]:
    if not isinstance(permissions, (list, tuple)) or not all(isinstance(item, str) for item in permissions):
        raise AccountError("Permissions must be a list.")
    if unknown := set(permissions) - set(ALL):
        raise AccountError(f"Unknown permission: {', '.join(sorted(unknown))}.")
    for item in permissions:
        if (needed := PERMISSIONS[item].needs) and needed not in permissions:
            raise AccountError(f"{PERMISSIONS[item].label} needs {PERMISSIONS[needed].label}.")
    return sorted(set(permissions))


def check_password(password) -> str:
    if not isinstance(password, str) or len(password) not in PASSWORD_LENGTH:
        raise AccountError("A password has 12 to 256 characters.")
    classes = sum((any(char.islower() for char in password), any(char.isupper() for char in password),
                   any(char.isdigit() for char in password), any(not char.isalnum() for char in password)))
    if classes < 3:
        raise AccountError("A password needs at least three of lower-case letters, upper-case letters, digits and symbols.")
    return password


# Whether this account is the only one left that has every permission and can sign in.
def last_administrator(accounts: Sequence[dict], identifier: str) -> bool:
    return [account["id"] for account in accounts
            if not account["blocked"] and set(account["permissions"]) == set(ALL)] == [identifier]


# Refuse a change that takes more rights than the actor has, or that leaves nobody in charge. actor is None for loaf on
# the host, whose user has every right over the deployment.
def check_change(actor: dict | None, target: dict | None, changes: dict, accounts: Sequence[dict], *,
                 delete: bool = False) -> None:
    own = set(ALL if actor is None else actor["permissions"])
    if target and not set(target["permissions"]) <= own:
        raise AccountError(f"{target['name']} has permissions that you do not have.")
    if not set(changes.get("permissions", ())) <= own:
        raise AccountError("You can give only permissions that you have.")
    loses = delete or changes.get("blocked") or ("permissions" in changes and set(changes["permissions"]) != set(ALL))
    if target and loses and last_administrator(accounts, target["id"]):
        raise AccountError(f"{target['name']} is the last administrator. Make another account an administrator first.")


# --- Passwords ---
def new_password() -> str:
    return secrets.token_urlsafe(18)


# scrypt with a random salt, as scrypt$N$r$p$SALT$HASH in base64.
def hash_password(password: str, *, n: int = 2 ** 14, r: int = 8, p: int = 1) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    match = HASH.fullmatch(stored)
    if not match:
        return False
    n, r, p = (int(match[index]) for index in (1, 2, 3))
    salt, expected = base64.b64decode(match[4]), base64.b64decode(match[5])
    digest = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=len(expected), maxmem=2 ** 27)
    return hmac.compare_digest(digest, expected)


# A hash that no password matches: checking it takes as long as a real one, so a sign-in does not tell which names exist.
NO_ACCOUNT = hash_password(secrets.token_urlsafe(24))
