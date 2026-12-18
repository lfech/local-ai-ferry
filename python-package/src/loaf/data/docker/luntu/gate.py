"""Sign-in gate of Luntu: only the accounts of loaf's accounts file reach Luntu, the research web UI.

usage: gate.py

Luntu has no accounts of its own and is not published itself. This gate is the published service: it shows a sign-in
form, keeps signed-in sessions in memory and forwards their requests to Luntu at LOAF_RESEARCH_UI_BACKEND, streams
included. Every forwarded request carries the signed account headers X-Loaf-Account, X-Loaf-Account-Time and
X-Loaf-Account-Signature (HMAC-SHA256 of "ACCOUNT\nTIME" with the signing key that only the gate and Luntu hold);
any such header that the browser sends is dropped. The accounts file holds one `NAME:scrypt$N$r$p$SALT$HASH` line per
account, which `loaf research ui-account` writes; the gate reads it once at start, so a changed file applies with a
restart, which also signs everybody out.
"""

import asyncio
import base64
import hashlib
import hmac
import html
import os
from pathlib import Path
import re
import secrets
import sys
import time
from urllib.parse import parse_qs

ACCOUNTS_FILE = Path(os.environ.get("LOAF_RESEARCH_UI_ACCOUNTS", "/run/secrets/research-ui-accounts"))
SIGNING_KEY_FILE = Path(os.environ.get("LOAF_RESEARCH_UI_SIGNING_KEY_FILE", "/run/secrets/research-ui-signing"))
ACCOUNT_HEADER = "X-Loaf-Account"
BACKEND = os.environ.get("LOAF_RESEARCH_UI_BACKEND", "http://research-ui-backend:7860")
LISTEN_PORT = 7860
# The namespace in the name keeps the gates of separate deployments on one host from signing each other out.
COOKIE = "loaf_research_ui_" + re.sub(r"[^A-Za-z0-9_-]", "_", os.environ.get("LOAF_RESEARCH_UI_NAMESPACE", "loaf"))
SESSION_SECONDS = 12 * 3600
MAX_SESSIONS = 256
FAILURE_DELAY = 1.0
MAX_SIGN_INS = 4
MAX_FORM_BYTES = 4096
ACCOUNT_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
HASH_FORMAT = re.compile(r"scrypt\$(\d+)\$(\d+)\$(\d+)\$([A-Za-z0-9+/=]+)\$([A-Za-z0-9+/=]+)")
# Transport headers end at each hop; the gate sets the forwarding headers itself.
HOP_HEADERS = {"connection", "keep-alive", "proxy-connection", "proxy-authenticate", "proxy-authorization", "te",
               "trailer", "transfer-encoding", "upgrade"}
LOGIN_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Luntu sign-in</title>
<style>body{{font-family:sans-serif;max-width:22rem;margin:4rem auto;padding:0 1rem}}label,input,button{{display:block;
width:100%;box-sizing:border-box;margin:.3rem 0}}input,button{{padding:.5rem}}p.error{{color:#b00020}}</style></head>
<body><h1>Luntu sign-in</h1><p>Sign in with the account that the loaf administrator gave you.</p>{message}
<form method="post" action="/loaf/login"><label>Account <input name="account" autocomplete="username" required
autofocus></label><label>Password <input name="password" type="password" autocomplete="current-password" required>
</label><button type="submit">Sign in</button></form></body></html>
"""


# --- Accounts and passwords: shared with loaf's training module, which writes the same format --- (RUI-3)
def hash_password(password: str, *, n: int = 2 ** 14, r: int = 8, p: int = 1, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


# The scrypt parameters, salt and digest of a stored hash, or None when hashlib.scrypt could not use them.
def hash_parts(stored: str) -> tuple[int, int, int, bytes, bytes] | None:
    match = HASH_FORMAT.fullmatch(stored)
    if match is None:
        return None
    n, r, p = (int(value) for value in match.group(1, 2, 3))
    if not (2 <= n <= 2 ** 16 and n & (n - 1) == 0 and 1 <= r <= 16 and 1 <= p <= 4):
        return None
    try:
        salt, expected = (base64.b64decode(value, validate=True) for value in match.group(4, 5))
    except ValueError:
        return None
    return (n, r, p, salt, expected) if salt and len(expected) >= 16 else None


def verify_password(password: str, stored: str) -> bool:
    parts = hash_parts(stored)
    if parts is None:
        return False
    n, r, p, salt, expected = parts
    digest = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=len(expected), maxmem=128 * 2 ** 20)
    return hmac.compare_digest(digest, expected)


def parse_accounts(text: str) -> dict[str, str]:
    """The accounts of a file's text by name; blank lines and # comments are skipped, anything else malformed fails."""
    accounts = {}
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, _, stored = line.partition(":")
        if not ACCOUNT_NAME.fullmatch(name) or hash_parts(stored) is None or name in accounts:
            raise ValueError(f"line {number} of the accounts file is not a unique NAME:scrypt$... entry")
        accounts[name] = stored
    return accounts


# --- Sessions ---
class Sessions:
    """Random session tokens in memory, each bound to one account until it expires."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.tokens: dict[str, tuple[str, float]] = {}

    def create(self, account: str) -> str:
        now = self.clock()
        self.tokens = {token: entry for token, entry in self.tokens.items() if entry[1] > now}
        if len(self.tokens) >= MAX_SESSIONS:
            # The oldest session gives way, so that sign-ins cannot exhaust memory.
            del self.tokens[min(self.tokens, key=lambda token: self.tokens[token][1])]
        token = secrets.token_urlsafe(32)
        self.tokens[token] = (account, now + SESSION_SECONDS)
        return token

    def account(self, token: str | None) -> str | None:
        entry = self.tokens.get(token) if token else None
        if entry is None or entry[1] <= self.clock():
            return None
        return entry[0]

    def end(self, token: str | None) -> None:
        if token:
            self.tokens.pop(token, None)


def same_origin(headers, scheme: str, host: str, method: str = "POST") -> bool:
    """Every request must come from the gate's own pages, or be a navigation that opens a page. Other ports of the
    same host are the same site for cookies, so a page of another local service could otherwise read the UI with the
    session; the UI's pages forbid frames, so a navigation shows them only in their own window."""
    origin = headers.get("Origin")
    if origin is not None and origin != f"{scheme}://{host}":
        return False
    if method == "GET" and headers.get("Sec-Fetch-Mode") == "navigate":
        return True
    return headers.get("Sec-Fetch-Site", "same-origin") in ("same-origin", "none")


def sign_account(account: str, key: bytes, now: float | None = None) -> dict[str, str]:
    """The three headers that tell Luntu who signed in: the account, Unix seconds and the lowercase hex HMAC-SHA256 of
    "ACCOUNT\nSECONDS" with the signing key."""
    seconds = str(int(time.time() if now is None else now))
    signature = hmac.new(key, f"{account}\n{seconds}".encode(), hashlib.sha256).hexdigest()
    return {ACCOUNT_HEADER: account, f"{ACCOUNT_HEADER}-Time": seconds, f"{ACCOUNT_HEADER}-Signature": signature}


def forwarded_headers(headers, account: str, key: bytes) -> dict[str, str]:
    """The request headers for Luntu: without transport headers, without any cookie, since Luntu needs none and the
    browser also sends the cookies of the host's other services, such as Open WebUI's session, and without any
    account header from the browser; the signed headers of the signed-in account take their place."""
    connection = {name.strip().lower() for name in headers.get("Connection", "").split(",")}
    kept = {name: value for name, value in headers.items()
            if name.lower() not in HOP_HEADERS and name.lower() not in connection
            and not name.lower().startswith(("x-forwarded-", "x-loaf-account"))
            and name.lower() not in ("authorization", "cookie")}
    return {**kept, **sign_account(account, key)}


def response_headers(headers) -> list[tuple[str, str]]:
    """Luntu's response headers for the browser: no transport or CORS headers, and Luntu never in a frame."""
    kept = [(name, value) for name, value in headers.items()
            if name.lower() not in HOP_HEADERS and name.lower() != "content-length"
            and not name.lower().startswith("access-control-") and name.lower() != "x-frame-options"]
    return [*kept, ("X-Frame-Options", "DENY")]


def login_page(message: str = "") -> str:
    return LOGIN_PAGE.format(message=f'<p class="error">{html.escape(message)}</p>' if message else "")


# --- The server --- (RUI-4)
def application(accounts: dict[str, str], key: bytes):
    from aiohttp import ClientSession, ClientTimeout, DummyCookieJar, web

    from aiohttp import ClientError

    sessions = Sessions()
    # A few sign-ins at a time; more are refused at once instead of queueing everybody behind them.
    sign_ins = asyncio.Semaphore(MAX_SIGN_INS)
    # Unknown accounts cost the same hashing as known ones, so the answer time does not reveal the account names.
    dummy = hash_password(secrets.token_urlsafe(18))

    def page(text: str, status: int = 200):
        return web.Response(text=text, status=status, content_type="text/html",
                            headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})

    async def sign_in(request):
        if request.method == "GET":
            return page(login_page())
        if not same_origin(request.headers, request.scheme, request.host):
            return web.Response(status=403)
        length = request.content_length
        if length is None or length > MAX_FORM_BYTES:
            return web.Response(status=413)
        if sign_ins.locked():
            return web.Response(status=429, headers={"Retry-After": "1"})
        async with sign_ins:
            # The whole form, also when it arrives in several pieces.
            try:
                body = await request.content.readexactly(length)
            except asyncio.IncompleteReadError:
                return web.Response(status=400)
            form = parse_qs(body.decode("utf-8", "replace"))
            account = form.get("account", [""])[0].strip().lower()
            password = form.get("password", [""])[0]
            stored = accounts.get(account)
            valid = await asyncio.to_thread(verify_password, password, stored or dummy) and stored is not None
            if not valid:
                print(f"research-ui-gate: failed sign-in for {account[:64]!r}", flush=True)
                # The slot stays taken through the pause, so parallel guesses are limited to the slots per second.
                await asyncio.sleep(FAILURE_DELAY)
                return page(login_page("The account or the password is wrong."), status=401)
        print(f"research-ui-gate: {account} signed in", flush=True)
        response = web.Response(status=303, headers={"Location": "/", "Cache-Control": "no-store"})
        response.set_cookie(COOKIE, sessions.create(account), max_age=SESSION_SECONDS, path="/", httponly=True,
                            samesite="Strict")
        return response

    async def sign_out(request):
        sessions.end(request.cookies.get(COOKIE))
        response = web.Response(status=303, headers={"Location": "/loaf/login", "Cache-Control": "no-store"})
        response.del_cookie(COOKIE, path="/")
        return response

    async def health(request):
        try:
            async with client.get(BACKEND + "/", timeout=ClientTimeout(total=4)) as reply:
                # Luntu answers 401 without the signed headers; any answer below 500 shows that it is up.
                return web.Response(status=200 if reply.status < 500 else 503)
        except Exception:
            return web.Response(status=503)

    async def forward(request):
        account = sessions.account(request.cookies.get(COOKIE))
        if account is None:
            if request.method in ("GET", "HEAD") and "text/html" in request.headers.get("Accept", ""):
                raise web.HTTPSeeOther("/loaf/login")
            return web.Response(status=401, headers={"Cache-Control": "no-store"})
        if not same_origin(request.headers, request.scheme, request.host, request.method):
            return web.Response(status=403)
        if request.headers.get("Upgrade"):
            return web.Response(status=501, text="WebSocket connections are not forwarded.")
        # Only a path, never an absolute address, may follow Luntu's address.
        if not request.raw_path.startswith("/") or request.raw_path.startswith("//"):
            return web.Response(status=400)

        body = request.content if request.body_exists else None
        response = None
        try:
            async with client.request(request.method, BACKEND + request.raw_path, headers=forwarded_headers(
                    request.headers, account, key), data=body, allow_redirects=False) as reply:
                response = web.StreamResponse(status=reply.status, reason=reply.reason)
                for name, value in response_headers(reply.headers):
                    response.headers.add(name, value)
                # The body passes undecoded, so its length is the upstream one.
                if reply.headers.get("Content-Length") is not None:
                    response.content_length = int(reply.headers["Content-Length"])
                await response.prepare(request)
                # Server-sent events and downloads pass through as they arrive.
                async for chunk in reply.content.iter_any():
                    await response.write(chunk)
                await response.write_eof()
                return response
        except (ClientError, OSError, asyncio.TimeoutError) as error:
            print(f"research-ui-gate: upstream request failed: {error!r}", flush=True)
            if response is not None and response.prepared:
                # The answer has begun; ending the connection is the only way to tell the browser it is incomplete.
                if request.transport is not None:
                    request.transport.close()
                return response
            return web.Response(status=502)

    async def start_client(app):
        nonlocal client
        # No cookie jar: sessions must never mix through the gate's own client.
        client = ClientSession(auto_decompress=False, cookie_jar=DummyCookieJar(),
                               timeout=ClientTimeout(total=None, sock_connect=10))
        yield
        await client.close()

    client = None
    app = web.Application(client_max_size=0)
    app.cleanup_ctx.append(start_client)
    app.router.add_route("GET", "/loaf/login", sign_in)
    app.router.add_route("POST", "/loaf/login", sign_in)
    app.router.add_route("GET", "/loaf/logout", sign_out)
    app.router.add_route("GET", "/loaf/health", health)
    app.router.add_route("*", "/{tail:.*}", forward)
    return app


def main() -> int:
    from aiohttp import web

    try:
        accounts = parse_accounts(ACCOUNTS_FILE.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        print(f"research-ui-gate: cannot read the accounts file: {error}", file=sys.stderr)
        return 1
    if not accounts:
        print("research-ui-gate: the accounts file has no accounts. Create one with "
              "'loaf research ui-account NAME'.", file=sys.stderr)
        return 1
    try:
        key = SIGNING_KEY_FILE.read_bytes().rstrip(b"\r\n")
    except OSError as error:
        print(f"research-ui-gate: cannot read the signing key: {error}", file=sys.stderr)
        return 1
    if len(key) < 16:
        print("research-ui-gate: the signing key is shorter than 16 bytes.", file=sys.stderr)
        return 1
    print(f"research-ui-gate: {len(accounts)} account(s), forwarding to {BACKEND}", flush=True)
    web.run_app(application(accounts, key), port=LISTEN_PORT, access_log=None, print=None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
