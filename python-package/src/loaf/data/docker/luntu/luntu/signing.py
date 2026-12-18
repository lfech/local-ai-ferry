"""The signed account header that research-ui-gate sends to Luntu (docs/proposals/llm-research/luntu.md section 8.3)."""

import hashlib
import hmac
import re
import time
from pathlib import Path

ACCOUNT_HEADER = "X-Loaf-Account"
TIME_HEADER = "X-Loaf-Account-Time"
SIGNATURE_HEADER = "X-Loaf-Account-Signature"
MAX_SKEW_SECONDS = 60
ACCOUNT_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")


def read_key(path: str | Path) -> bytes:
    """The signing key of a secret file; trailing line breaks are not part of it, on the gate's side as well."""
    key = Path(path).read_bytes().rstrip(b"\r\n")
    if len(key) < 16:
        raise ValueError(f"{path} holds no signing key of at least 16 bytes")
    return key


def sign(key: bytes, account: str, timestamp: int) -> str:
    return hmac.new(key, f"{account}\n{timestamp}".encode(), hashlib.sha256).hexdigest()


def headers(key: bytes, account: str, timestamp: int | None = None) -> dict[str, str]:
    timestamp = int(time.time()) if timestamp is None else timestamp
    return {ACCOUNT_HEADER: account, TIME_HEADER: str(timestamp), SIGNATURE_HEADER: sign(key, account, timestamp)}


def verified_account(key: bytes, request_headers, now: float | None = None) -> str | None:
    """The account of a request whose headers are complete, correctly signed and fresh; otherwise None."""
    account = request_headers.get(ACCOUNT_HEADER, "")
    stamp = request_headers.get(TIME_HEADER, "")
    signature = request_headers.get(SIGNATURE_HEADER, "")
    if not (account and stamp and signature) or not ACCOUNT_NAME.fullmatch(account) or not (stamp.isascii() and stamp.isdecimal()):
        return None
    if abs((time.time() if now is None else now) - int(stamp)) > MAX_SKEW_SECONDS:
        return None
    if not hmac.compare_digest(signature.encode(), sign(key, account, int(stamp)).encode()):
        return None
    return account
