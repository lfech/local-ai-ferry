"""Short-lived Ferry account assertions for the WebUI-to-inference hop."""

import base64
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit


HEADER = "X-Ferry-Inference-Identity"
LIFETIME = 30
ORIGIN = os.environ.get("LOAF_INFERENCE_ORIGIN", "").rstrip("/")
# The [vllm] router's origin, which takes the same assertions for WebUI's OpenAI connection.
VLLM_ORIGIN = os.environ.get("LOAF_INFERENCE_VLLM_ORIGIN", "").rstrip("/")
ISSUER = os.environ.get("LOAF_WEBUI_LOGIN_ISSUER", "")
KEY_FILE = os.environ.get("LOAF_INFERENCE_KEY_FILE", "")


def encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def sign(key: bytes, audience: str, account: str, method: str, target: str) -> str:
    claims = {"aud": audience, "sub": account, "method": method, "target": target,
              "exp": int(time.time()) + LIFETIME}
    payload = encode(json.dumps(claims, separators=(",", ":")).encode())
    signature = hmac.digest(key, payload.encode("ascii"), "sha256")
    return f"{payload}.{encode(signature)}"


def authenticate(key: bytes, audience: str, token: str, method: str, target: str) -> str | None:
    if len(key) < 32 or len(token) > 4096 or not re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token):
        return None
    payload, signature = token.split(".")
    if not hmac.compare_digest(signature, encode(hmac.digest(key, payload.encode("ascii"), "sha256"))):
        return None
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (ValueError, RecursionError):
        return None
    if not isinstance(claims, dict):
        return None
    account, expiry = claims.get("sub"), claims.get("exp")
    if (claims.get("aud") == audience and claims.get("method") == method and claims.get("target") == target
            and isinstance(account, str) and re.fullmatch(r"[0-9a-f]{64}", account)
            and type(expiry) is int and 0 < expiry - time.time() <= LIFETIME):
        return account
    return None


def forwarded_headers(headers, url, method, request, user):
    """Strip reserved input and sign only for the exact internal origin and authenticated account."""
    headers = {name: value for name, value in headers.items() if name.lower() != HEADER.lower()}
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    if not ORIGIN or origin not in (ORIGIN, VLLM_ORIGIN):
        return headers, False

    headers = {name: value for name, value in headers.items() if name.lower() not in ("authorization", "cookie")}
    state = getattr(request, "state", None)
    claims = getattr(state, "claims", {})
    authenticated = getattr(state, "user", None)
    if (ISSUER and KEY_FILE and user and authenticated and user.id == authenticated.id
            and getattr(state, "auth_type", None) == "jwt" and claims.get("loaf_issuer") == ISSUER
            and claims.get("auth_method") == "oauth"):
        subject = ((authenticated.oauth or {}).get("oidc") or {}).get("sub")
        if isinstance(subject, str) and re.fullmatch(r"[A-Za-z0-9]{24}", subject):
            key = Path(KEY_FILE).read_bytes()
            if len(key) >= 32:
                account = sha256(f"{ISSUER.rstrip('/')}/\0{subject}".encode()).hexdigest()
                target = parts.path or "/"
                if parts.query:
                    target += "?" + parts.query
                headers[HEADER] = sign(key, origin, account, method, target)
    return headers, True
