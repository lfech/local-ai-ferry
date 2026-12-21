"""Signed actor tokens that the sign-in gate issues for Luntu, the command guard and the runner.

The gate signs the signed-in account and its permissions, and Luntu forwards the token on every call to the guard and
the runner. The key belongs to the gate, the guard and the runner only; Luntu never receives it, so a compromised Luntu
web app cannot mint an identity or call the privileged services as another account.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from typing import Iterable

ACTOR_HEADER = "X-Loaf-Actor"
ACTOR_TTL_SECONDS = 15 * 60
ACTOR_SKEW_SECONDS = 30
ACCOUNT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
PERMISSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}")
MAX_PERMISSIONS = 128


def issue(key: bytes, account: str, permissions: Iterable[str], now: float | None = None) -> str:
    """The token of an account at this time: base64url(JSON) plus a dot and the hex HMAC-SHA256 of the payload."""
    if not isinstance(account, str) or not ACCOUNT_NAME.fullmatch(account):
        raise ValueError("the account id is malformed")
    if isinstance(permissions, (str, bytes)):
        raise ValueError("the permissions must be a sequence")
    held = sorted(set(permissions))
    if len(held) > MAX_PERMISSIONS or any(not isinstance(item, str) or not PERMISSION.fullmatch(item) for item in held):
        raise ValueError("the permissions are malformed")
    payload = json.dumps({"a": account, "p": held, "t": int(time.time() if now is None else now)},
                         separators=(",", ":"), sort_keys=True).encode("utf-8")
    encoded = base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")
    signature = hmac.new(key, encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{encoded}.{signature}"


def verify(key: bytes, token: str | None, now: float | None = None) -> dict | None:
    """The claims of a valid, fresh token: {"account", "permissions", "time"}; otherwise None."""
    if not key or not isinstance(token, str) or token.count(".") != 1 or len(token) > 16384:
        return None
    encoded, signature = token.split(".", 1)
    if not encoded or len(signature) != 64:
        return None
    expected = hmac.new(key, encoded.encode("ascii", "ignore"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature.encode("ascii", "ignore"), expected.encode("ascii")):
        return None
    try:
        raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        claims = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(claims, dict) or set(claims) != {"a", "p", "t"}:
        return None
    account, permissions, stamp = claims["a"], claims["p"], claims["t"]
    if not isinstance(account, str) or not ACCOUNT_NAME.fullmatch(account):
        return None
    if not isinstance(permissions, list) or len(permissions) > MAX_PERMISSIONS:
        return None
    if any(not isinstance(item, str) or not PERMISSION.fullmatch(item) for item in permissions):
        return None
    if not isinstance(stamp, int) or isinstance(stamp, bool):
        return None
    current = time.time() if now is None else now
    if stamp - current > ACTOR_SKEW_SECONDS or current - stamp > ACTOR_TTL_SECONDS:
        return None
    return {"account": account, "permissions": permissions, "time": stamp}
