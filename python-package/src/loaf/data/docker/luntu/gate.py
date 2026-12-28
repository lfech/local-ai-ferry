"""Sign-in gate of Luntu: only signed-in accounts of luntu-guard reach Luntu, the research web UI.

usage: gate.py

Luntu has no accounts of its own and is not published itself. This gate is the published service: it shows a sign-in
form, keeps signed-in sessions and forwards their requests to Luntu at LOAF_RESEARCH_UI_BACKEND, streams included.
Sign-ins and account checks go to luntu-guard at LOAF_RESEARCH_UI_GUARD with the gate's bearer key; the guard holds the
settings database and decides whether an account exists, its password fits and it is not blocked or changed. Every
forwarded request carries the signed account headers X-Loaf-Account, X-Loaf-Account-Time and X-Loaf-Account-Signature
(HMAC-SHA256 of "ACCOUNT\nTIME" with the signing key that only the gate and Luntu hold), plus a gate-signed actor token
in X-Loaf-Actor with the account's permissions; the account is the stable internal id, so a renamed account keeps its
data. Any such header that the browser sends is dropped. Requests that carry a password or answer with a secret
(PASSWORD_PATHS) go to the guard and never to Luntu. Failed sign-ins are limited per account before the guard sees
them, and the account is briefly locked after too many failures.
"""

import asyncio
import base64
import hashlib
import hmac
import html
import json
import os
import tempfile
from pathlib import Path
import re
import secrets
import sys
import time
from typing import Any
from urllib.parse import parse_qs, quote

from loaf import actor

try:
    from aiohttp import ClientError, ClientSession, ClientTimeout, DummyCookieJar, web
except ImportError:  # the pages, the sessions and the signatures work without a server
    pass

SIGNING_KEY_FILE = Path(os.environ.get("LOAF_RESEARCH_UI_SIGNING_KEY_FILE", "/run/secrets/research-ui-signing"))
ACTOR_KEY_FILE = Path(os.environ.get("LOAF_RESEARCH_UI_ACTOR_KEY_FILE", "/run/secrets/luntu-actor-key"))
ACCOUNT_HEADER = "X-Loaf-Account"
BACKEND = os.environ.get("LOAF_RESEARCH_UI_BACKEND", "http://research-ui-backend:7860")
GUARD = os.environ.get("LOAF_RESEARCH_UI_GUARD", "http://luntu-guard:8091")
GUARD_KEY_FILE = Path(os.environ.get("LOAF_RESEARCH_UI_GUARD_KEY_FILE", "/run/secrets/luntu-guard-key"))
# Sessions outlive a gate container restart: tokens and wall-clock expiry live on this volume, owner-only.
SESSIONS_FILE = Path(os.environ.get("LOAF_RESEARCH_UI_SESSIONS", "/gate/sessions.json"))
LISTEN_PORT = 7860
# The app lives below this path so the session cookie, scoped to the same path, is not sent to other services on the
# local host. Cookies ignore ports, and a path is the only scope the browser offers on one host name.
BASE_PATH = "/luntu"
COOKIE_PATH = BASE_PATH
# The namespace in the name keeps the gates of separate deployments on one host from signing each other out.
COOKIE = "loaf_research_ui_" + re.sub(r"[^A-Za-z0-9_-]", "_", os.environ.get("LOAF_RESEARCH_UI_NAMESPACE", "loaf"))
SESSION_SECONDS = 12 * 3600
MAX_SESSIONS = 256
FAILURE_DELAY = 1.0
MAX_SIGN_INS = 4
LOGIN_FAILURES = 5
LOGIN_LOCK_SECONDS = 60
MAX_TRACKED_ACCOUNTS = 1024
MAX_FORM_BYTES = 4096
# Encrypting the secrets also starts a container and derives keys.
PASSWORD_SECONDS = 120.0
ACCOUNT_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
HASH_FORMAT = re.compile(r"scrypt\$(\d+)\$(\d+)\$(\d+)\$([A-Za-z0-9+/=]+)\$([A-Za-z0-9+/=]+)")
# The browser's requests that the guard answers instead of Luntu, and their paths there.
PASSWORD_PATHS = {"/api/me/password": "/auth/password", "/api/system/secrets/seal": "/auth/secrets/seal",
                  "/api/system/secrets/derive": "/auth/secrets/derive",
                  "/api/system/backups/{id}/unlock": "/auth/backups/{id}/unlock",
                  "/api/system/backups/password": "/auth/backups/password",
                  "/api/system/secrets/{id}/show": "/auth/secrets/{id}/show",
                  "/api/accounts/{id}/password": "/auth/accounts/{id}/password"}
# Luntu answers the list at this path, but a new account comes with its password.
ACCOUNTS_PATH, NEW_ACCOUNT_PATH = "/api/accounts", "/auth/accounts"
# Transport headers end at each hop; the gate sets the forwarding headers itself.
HOP_HEADERS = {"connection", "keep-alive", "proxy-connection", "proxy-authenticate", "proxy-authorization", "te",
               "trailer", "transfer-encoding", "upgrade"}
# The sign-in page is one static document with no external request. Its style and script are inline and allowed by
# hash in the Content-Security-Policy (no 'unsafe-inline'). The palette and the `luntu-theme` key (system, light,
# dark) are those of the Luntu frontend, so the choice carries over to the app on the same origin.
LOGIN_STYLE = """
:root{color-scheme:light dark;--bg:light-dark(#fff,#171717);--card:light-dark(#fff,#212121);--sunk:light-dark(#f3f4f6,#2a2a2a);
--line:light-dark(#e2e4e8,#353535);--text:light-dark(#1b1c1f,#ececec);--muted:light-dark(#5b6270,#a3a3a3);
--accent:light-dark(#2c5fe6,#6e9bff);--accent-ink:light-dark(#fff,#0c1020);--bad:light-dark(#c42b2b,#ff7b72);
--sky1:light-dark(#dbe7ff,#0d1430);--sky2:light-dark(#f6efe6,#27254f);--moon:light-dark(#ffe9a8,#f1ecd2);
--sea1:light-dark(#7ea4f2,#1b2a63);--sea2:light-dark(#4f7ae0,#121c45);--sea3:light-dark(#2c5fe6,#0b1230);
--hull:light-dark(#1f2a4d,#0a0e22);--shadow:light-dark(0 8px 30px rgb(0 0 0/.14),0 8px 30px rgb(0 0 0/.55))}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;padding:1rem;background:var(--bg);color:var(--text);
font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}
main{display:grid;grid-template-columns:1fr 1fr;width:min(52rem,100%);background:var(--card);border:1px solid var(--line);
border-radius:16px;box-shadow:var(--shadow);overflow:hidden}
.art{background:var(--sky1);min-height:100%}.art svg{display:block;width:100%;height:100%;object-fit:cover}
.panel{padding:2.2rem 2rem;display:flex;flex-direction:column;justify-content:center}
h1{margin:0 0 .3rem;font-size:1.6rem;letter-spacing:.02em}.lead{margin:0 0 1.2rem;color:var(--muted)}
label{display:block;margin:.7rem 0;font-size:.85rem;color:var(--muted)}
input{display:block;width:100%;margin-top:.25rem;padding:.6rem .7rem;font:inherit;color:var(--text);background:var(--bg);
border:1px solid var(--line);border-radius:8px}
button{font:inherit;cursor:pointer}
.go{width:100%;margin-top:.8rem;padding:.65rem;font-weight:600;color:var(--accent-ink);background:var(--accent);border:0;border-radius:8px}
.go:hover{filter:brightness(1.08)}
a.go{display:block;text-align:center;text-decoration:none}
.detail{margin:.8rem 0;padding:.5rem .7rem;border:1px dashed var(--line);border-radius:8px;background:var(--sunk);color:var(--muted);overflow-wrap:anywhere}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
p.error{margin:0 0 .6rem;padding:.5rem .7rem;color:var(--bad);border:1px solid var(--bad);border-radius:8px}
#theme{position:fixed;top:.8rem;right:.8rem;padding:.35rem .7rem;font-size:.8rem;color:var(--muted);background:var(--card);
border:1px solid var(--line);border-radius:999px}
#theme:hover{color:var(--text)}
.sky{fill:none}.s1{stop-color:var(--sky1)}.s2{stop-color:var(--sky2)}.moon{fill:var(--moon)}.halo{fill:var(--moon);opacity:.18}
.w1{fill:var(--sea1)}.w2{fill:var(--sea2)}.w3{fill:var(--sea3)}.hull{fill:var(--hull)}.cabin{fill:var(--moon)}.glint{fill:var(--moon);opacity:.45}
@media(max-width:40rem){main{grid-template-columns:1fr}.art{height:11rem}.panel{padding:1.5rem 1.2rem}}
"""
LOGIN_SCRIPT = """
(function(){var K="luntu-theme",R=document.documentElement,N=["system","light","dark"];
function get(){try{var t=localStorage.getItem(K);return t==="light"||t==="dark"?t:"system"}catch(e){return"system"}}
function apply(t){if(t==="system")delete R.dataset.theme;else R.dataset.theme=t}
apply(get());
document.addEventListener("DOMContentLoaded",function(){var b=document.getElementById("theme");
function show(){var t=get();b.textContent="Theme: "+t;b.setAttribute("aria-label","Theme: "+t+". Activate to change.")}
b.hidden=false;show();
b.addEventListener("click",function(){var t=N[(N.indexOf(get())+1)%3];
try{if(t==="system")localStorage.removeItem(K);else localStorage.setItem(K,t)}catch(e){}apply(t);show()})})})();
"""
LOGIN_ART = """<svg viewBox="0 0 400 520" preserveAspectRatio="xMidYMid slice" role="img" aria-label="A ferry sailing on calm water under the moon">
<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop class="s1" offset="0"/><stop class="s2" offset="1"/></linearGradient></defs>
<rect width="400" height="520" fill="url(#g)"/>
<circle class="halo" cx="270" cy="130" r="82"/><circle class="halo" cx="270" cy="130" r="56"/><circle class="moon" cx="270" cy="130" r="34"/>
<path class="w1" d="M0 300 Q50 286 100 300 T200 300 T300 300 T400 300 V520 H0Z"/>
<rect class="glint" x="252" y="306" width="36" height="3" rx="1.5"/><rect class="glint" x="260" y="318" width="20" height="3" rx="1.5"/>
<g><path class="hull" d="M118 292 H262 L246 322 H134Z"/><rect class="hull" x="150" y="268" width="84" height="24" rx="3"/>
<rect class="cabin" x="160" y="276" width="12" height="8" rx="2"/><rect class="cabin" x="180" y="276" width="12" height="8" rx="2"/>
<rect class="cabin" x="200" y="276" width="12" height="8" rx="2"/><rect class="hull" x="204" y="248" width="16" height="22" rx="2"/></g>
<path class="w2" d="M0 330 Q60 312 120 330 T240 330 T360 330 T480 330 V520 H0Z"/>
<path class="w3" d="M0 380 Q70 362 140 380 T280 380 T420 380 V520 H0Z"/>
<path class="w1" opacity=".35" d="M0 440 Q80 424 160 440 T320 440 T480 440 V520 H0Z"/></svg>"""
# The tab icon (moon over two waves, the sign-in picture's palette) is a fixed response without sign-in; web/static/favicon.svg
# is the same file for the signed-in app (a test keeps them equal).
FAVICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><clipPath id="r"><rect width="32" height="32" rx="7"/></clipPath><g clip-path="url(#r)"><rect width="32" height="32" fill="#16224f"/><circle cx="21" cy="11" r="6.5" fill="#ffe9a8"/><path d="M0 19Q4 16 8 19T16 19T24 19T32 19V32H0Z" fill="#4f7ae0"/><path d="M0 25Q4 22 8 25T16 25T24 25T32 25V32H0Z" fill="#2c5fe6"/></g></svg>
"""
LOGIN_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark"><title>Luntu sign-in</title>
<link rel="icon" href="/luntu/favicon.svg" type="image/svg+xml">
<style>%STYLE%</style><script>%SCRIPT%</script></head>
<body><button id="theme" type="button" hidden></button>
<main><div class="art">%ART%</div><div class="panel"><h1>Luntu</h1>
<p class="lead">Sign in with the account that the loaf administrator gave you.</p>%MESSAGE%
<form method="post" action="/luntu/login"><label>Account <input name="account" autocomplete="username" required
autofocus></label><label>Password <input name="password" type="password" autocomplete="current-password" required>
</label><button class="go" type="submit">Sign in</button></form></div></main></body></html>
"""
LOGIN_PAGE = LOGIN_PAGE.replace("%STYLE%", LOGIN_STYLE).replace("%SCRIPT%", LOGIN_SCRIPT).replace("%ART%", LOGIN_ART)
ERROR_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark"><title>%TITLE% · Luntu</title>
<link rel="icon" href="/luntu/favicon.svg" type="image/svg+xml">
<style>%STYLE%</style><script>%SCRIPT%</script></head>
<body><button id="theme" type="button" hidden></button>
<main><div class="art">%ART%</div><div class="panel"><div class="muted small">HTTP %STATUS%</div><h1>%TITLE%</h1>
<p class="lead">%MESSAGE%</p><div class="detail">%DETAIL%</div>
<a class="go" href="/luntu/">Back to the dock</a></div></main></body></html>
"""
ERROR_PAGE = ERROR_PAGE.replace("%STYLE%", LOGIN_STYLE).replace("%SCRIPT%", LOGIN_SCRIPT).replace("%ART%", LOGIN_ART)


# The funny HTML page the gate shows when it cannot forward to Luntu; it uses the Luntu palette and the sign-in art.
def error_page(status: int, title: str, message: str, detail: str = "") -> str:
    return (ERROR_PAGE.replace("%TITLE%", html.escape(title)).replace("%STATUS%", str(int(status)))
            .replace("%MESSAGE%", html.escape(message)).replace("%DETAIL%", html.escape(detail)))


LOGIN_CSP = ("default-src 'none'; style-src 'sha256-%s'; script-src 'sha256-%s'; img-src 'self'; form-action 'self'; "
             "frame-ancestors 'none'; base-uri 'none'" % tuple(
                 base64.b64encode(hashlib.sha256(part.encode()).digest()).decode() for part in (LOGIN_STYLE, LOGIN_SCRIPT)))


# --- Accounts and passwords: shared with loaf's training module, which writes the same format --- (RUI-3)
def hash_password(password: str, *, n: int = 2 ** 16, r: int = 8, p: int = 1, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32, maxmem=128 * 2 ** 20)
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
    """Random session tokens bound to one account id and revision until a wall-clock expiry; optionally saved."""

    def __init__(self, clock=time.time, path: Path | None = None):
        self.clock = clock
        self.path = path
        self.tokens: dict[str, tuple[str, float, int | None]] = {}
        if path is not None:
            self.load()

    def load(self) -> None:
        if self.path is None:
            return
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            return
        if not isinstance(stored, dict):
            return
        now = self.clock()
        for token, entry in stored.items():
            if (isinstance(token, str) and isinstance(entry, list) and len(entry) in (2, 3)
                    and isinstance(entry[0], str) and isinstance(entry[1], (int, float))
                    and not isinstance(entry[1], bool) and entry[1] > now):
                revision = entry[2] if len(entry) == 3 and isinstance(entry[2], int) \
                    and not isinstance(entry[2], bool) else None
                self.tokens[token] = (entry[0], float(entry[1]), revision)

    def save(self) -> None:
        if self.path is None:
            return
        now = self.clock()
        self.tokens = {token: entry for token, entry in self.tokens.items() if entry[1] > now}
        data = {token: [account, expires, *([] if revision is None else [revision])]
                for token, (account, expires, revision) in self.tokens.items()}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", dir=self.path.parent, prefix=".sessions-", delete=False,
                                             encoding="utf-8") as handle:
                json.dump(data, handle)
                temporary = Path(handle.name)
            temporary.chmod(0o600)
            temporary.replace(self.path)
        except OSError as error:
            print(f"luntu-gate: cannot save sessions: {error}", file=sys.stderr, flush=True)

    def create(self, account: str, revision: int | None = None) -> str:
        now = self.clock()
        self.tokens = {token: entry for token, entry in self.tokens.items() if entry[1] > now}
        if len(self.tokens) >= MAX_SESSIONS:
            # The oldest session gives way, so that sign-ins cannot exhaust memory.
            del self.tokens[min(self.tokens, key=lambda token: self.tokens[token][1])]
        token = secrets.token_urlsafe(32)
        self.tokens[token] = (account, now + SESSION_SECONDS, revision)
        self.save()
        return token

    def entry(self, token: str | None) -> tuple[str, int | None] | None:
        stored = self.tokens.get(token) if token else None
        if token is None or stored is None:
            return None
        if stored[1] <= self.clock():
            self.tokens.pop(token, None)
            self.save()
            return None
        return stored[0], stored[2]

    def account(self, token: str | None) -> str | None:
        entry = self.entry(token)
        return entry[0] if entry else None

    def end(self, token: str | None) -> None:
        if token and self.tokens.pop(token, None) is not None:
            self.save()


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


def forwarded_headers(headers, account: str, key: bytes, actor_token: str | None = None) -> dict[str, str]:
    """The request headers for Luntu: without transport headers, without any cookie, since Luntu needs none and the
    browser also sends the cookies of the host's other services, such as Open WebUI's session, and without any
    account or actor header from the browser; the signed headers of the signed-in account take their place."""
    connection = {name.strip().lower() for name in headers.get("Connection", "").split(",")}
    kept = {name: value for name, value in headers.items()
            if name.lower() not in HOP_HEADERS and name.lower() not in connection
            and not name.lower().startswith(("x-forwarded-", "x-loaf-"))
            and name.lower() not in ("authorization", "cookie")}
    forwarded = {**kept, **sign_account(account, key)}
    if actor_token is not None:
        forwarded[actor.ACTOR_HEADER] = actor_token
    return forwarded


def response_headers(headers) -> list[tuple[str, str]]:
    """Luntu's response headers for the browser: no transport or CORS headers, and Luntu never in a frame."""
    kept = [(name, value) for name, value in headers.items()
            if name.lower() not in HOP_HEADERS and name.lower() != "content-length"
            and not name.lower().startswith("access-control-") and name.lower() != "x-frame-options"]
    return [*kept, ("X-Frame-Options", "DENY")]


def login_page(message: str = "") -> str:
    return LOGIN_PAGE.replace("%MESSAGE%", f'<p class="error" role="alert">{html.escape(message)}</p>' if message else "")


# --- The command guard --- (CTL-2, RUI-2)
class GuardUnavailable(Exception):
    """The command guard cannot be reached or its key file cannot be read."""


class Guard:
    """The HTTP client of luntu-guard: sign-ins and account checks use the gate's bearer key."""

    def __init__(self, url: str, key_file, timeout: float = 10.0):
        self.url = url.rstrip("/")
        self.key_file = Path(key_file)
        self.timeout = timeout
        self.session: Any = None

    def bearer(self) -> str:
        try:
            key = self.key_file.read_bytes().rstrip(b"\r\n")
        except OSError as exc:
            raise GuardUnavailable(f"cannot read the guard key: {exc}") from exc
        if not key:
            raise GuardUnavailable(f"the guard key file {self.key_file} is empty")
        try:
            return key.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise GuardUnavailable("the guard key is not text") from exc

    async def start(self) -> None:
        self.session = ClientSession(cookie_jar=DummyCookieJar(), timeout=ClientTimeout(total=self.timeout))

    async def close(self) -> None:
        if self.session is not None:
            await self.session.close()
            self.session = None

    async def call(self, method: str, path: str, body=None, headers=None, timeout: float | None = None):
        if self.session is None or self.session.closed:
            await self.start()
        headers = {**(headers or {}), "Authorization": f"Bearer {self.bearer()}"}
        try:
            async with self.session.request(method, self.url + path, json=body, headers=headers,
                                            timeout=ClientTimeout(total=timeout or self.timeout)) as response:
                if response.status == 204:
                    return 204, {}
                try:
                    return response.status, await response.json(content_type=None)
                except ValueError:
                    return response.status, {"error": f"the guard answered {response.status}"}
        except (ClientError, asyncio.TimeoutError, OSError) as exc:
            raise GuardUnavailable(f"the guard is not reachable: {type(exc).__name__}") from exc

    async def sign_in(self, name: str, password: str):
        return await self.call("POST", "/auth/sign-in", {"name": name, "password": password})

    async def account(self, identifier: str):
        return await self.call("GET", f"/auth/accounts/{quote(identifier, safe='')}")

    async def with_password(self, path: str, body: dict, account: str, actor_token: str):
        return await self.call("POST", path, body, {ACCOUNT_HEADER: account, actor.ACTOR_HEADER: actor_token},
                               PASSWORD_SECONDS)


# --- The server --- (RUI-4)
def page(text: str, status: int = 200):
    return web.Response(text=text, status=status, content_type="text/html",
                        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                                 "Content-Security-Policy": LOGIN_CSP, "Referrer-Policy": "same-origin",
                                 "X-Content-Type-Options": "nosniff"})


class Gate:
    """The published server: it signs accounts in, answers what holds a password and forwards the rest to Luntu."""

    def __init__(self, key: bytes, sessions=None, guard=None, actor_key: bytes = b""):
        self.key, self.actor_key, self.guard = key, actor_key, guard
        self.sessions = sessions if sessions is not None else Sessions()
        # A few sign-ins at a time; more are refused at once instead of queueing everybody behind them.
        self.sign_ins = asyncio.Semaphore(MAX_SIGN_INS)
        self.failures: dict[str, list[float]] = {}
        # Both start with the server.
        self.client: Any = None
        self.guard_client: Any = None

    async def start_client(self, app):
        # No cookie jar: sessions must never mix through the gate's own client.
        self.client = ClientSession(auto_decompress=False, cookie_jar=DummyCookieJar(),
                                    timeout=ClientTimeout(total=None, sock_connect=10))
        self.guard_client = self.guard if self.guard is not None else Guard(GUARD, GUARD_KEY_FILE)
        if hasattr(self.guard_client, "start"):
            await self.guard_client.start()
        try:
            yield
        finally:
            await self.client.close()
            if hasattr(self.guard_client, "close"):
                await self.guard_client.close()

    def login_locked(self, name: str) -> bool:
        entries = self.failures.get(name)
        if not entries:
            return False
        if len(entries) < LOGIN_FAILURES:
            return False
        if entries[-1] + LOGIN_LOCK_SECONDS <= time.time():
            self.failures.pop(name, None)
            return False
        return True

    def record_failure(self, name: str) -> None:
        now = time.time()
        entries = self.failures.get(name)
        if entries is None:
            if len(self.failures) >= MAX_TRACKED_ACCOUNTS:
                oldest = min(self.failures, key=lambda item: self.failures[item][-1])
                self.failures.pop(oldest, None)
            entries = self.failures[name] = []
        elif entries and entries[-1] + LOGIN_LOCK_SECONDS <= now:
            entries.clear()
        entries.append(now)

    def bad_gateway(self, request, detail: str):
        if "text/html" in request.headers.get("Accept", ""):
            return page(error_page(502, "502 — The ferry lost the mainland",
                                   "The command guard is not answering right now. The dockmaster is checking the rope.",
                                   detail), status=502)
        return web.Response(status=502, text="The command guard is not answering right now."
                            + (f" {detail}" if detail else ""), content_type="text/plain")

    async def favicon(self, request):
        return web.Response(text=FAVICON, content_type="image/svg+xml",
                            headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"})

    async def sign_in(self, request):
        if request.method == "GET":
            return page(login_page())
        if not same_origin(request.headers, request.scheme, request.host):
            return web.Response(status=403)
        length = request.content_length
        if length is None or length > MAX_FORM_BYTES:
            return web.Response(status=413)
        if self.sign_ins.locked():
            return web.Response(status=429, headers={"Retry-After": "1"})
        async with self.sign_ins:
            # The whole form, also when it arrives in several pieces.
            try:
                body = await request.content.readexactly(length)
            except asyncio.IncompleteReadError:
                return web.Response(status=400)
            form = parse_qs(body.decode("utf-8", "replace"))
            account = form.get("account", [""])[0].strip().lower()
            password = form.get("password", [""])[0]
            if self.login_locked(account):
                print(f"luntu-gate: failed sign-in for {account[:64]!r} (locked)", flush=True)
                await asyncio.sleep(FAILURE_DELAY)
                return page(login_page("The account or the password is wrong."), status=401)
            try:
                status, answer = await self.guard_client.sign_in(account, password)
            except GuardUnavailable as exc:
                print(f"luntu-gate: sign-in check failed: {exc}", flush=True)
                return self.bad_gateway(request, str(exc))
            if status == 200:
                if not isinstance(answer, dict) or not isinstance(answer.get("id"), str):
                    print("luntu-gate: the guard answered an invalid sign-in", flush=True)
                    return self.bad_gateway(request, "the guard answered an invalid sign-in")
                if not answer.get("blocked"):
                    account_id = answer["id"]
                    revision = answer.get("revision")
                    if not isinstance(revision, int) or isinstance(revision, bool):
                        revision = None
                    shown = answer.get("name") if isinstance(answer.get("name"), str) else account
                    self.failures.pop(account, None)
                    print(f"luntu-gate: {shown} signed in", flush=True)
                    response = web.Response(status=303, headers={"Location": "/luntu/?signed-in",
                                                                  "Cache-Control": "no-store"})
                    response.set_cookie(COOKIE, self.sessions.create(account_id, revision), max_age=SESSION_SECONDS,
                                        path=COOKIE_PATH, httponly=True, samesite="Strict")
                    return response
            elif status not in (400, 401, 403):
                print(f"luntu-gate: the guard answered {status} at sign-in", flush=True)
                return self.bad_gateway(request, f"the guard answered {status}")
            self.record_failure(account)
            print(f"luntu-gate: failed sign-in for {account[:64]!r}", flush=True)
            # The guard verifies against a dummy hash when the account does not exist; the gate keeps the same answer
            # and pause for every refusal, and the slot stays taken through the pause, so parallel guesses are limited.
            await asyncio.sleep(FAILURE_DELAY)
            return page(login_page("The account or the password is wrong."), status=401)

    async def sign_out(self, request):
        self.sessions.end(request.cookies.get(COOKIE))
        response = web.Response(status=303, headers={"Location": "/luntu/login", "Cache-Control": "no-store"})
        response.del_cookie(COOKIE, path=COOKIE_PATH)
        return response

    async def health(self, request):
        try:
            async with self.client.get(BACKEND + "/", timeout=ClientTimeout(total=4)) as reply:
                # Luntu answers 401 without the signed headers; any answer below 500 shows that it is up.
                return web.Response(status=200 if reply.status < 500 else 503)
        except Exception:
            return web.Response(status=503)

    async def restore_status(self, request):
        # CTL-14: the progress of a restore that pauses Luntu. It needs no sign-in, because a restore of the accounts can
        # end the sessions, and it holds a title and a progress text only.
        try:
            status, answer = await self.guard_client.call("GET", "/auth/restore-status")
        except GuardUnavailable as exc:
            return web.json_response({"error": str(exc)}, status=502, headers={"Cache-Control": "no-store"})
        if status != 200 or not isinstance(answer, dict):
            return web.json_response({"error": f"the guard answered {status}"}, status=502,
                                     headers={"Cache-Control": "no-store"})
        return web.json_response(answer, headers={"Cache-Control": "no-store"})

    async def signed_in(self, request):
        """The account of the request's session and its actor token, or the answer that refuses the request."""
        token = request.cookies.get(COOKIE)
        entry = self.sessions.entry(token)
        account, revision = (entry[0], entry[1]) if entry else (None, None)
        permissions = []
        if account is not None:
            try:
                status, answer = await self.guard_client.account(account)
            except GuardUnavailable as exc:
                print(f"luntu-gate: account check failed: {exc}", flush=True)
                return self.bad_gateway(request, str(exc))
            if status in (403, 404):
                self.sessions.end(token)
                account = None
            elif status != 200 or not isinstance(answer, dict):
                print(f"luntu-gate: the guard answered {status} at the account check", flush=True)
                return self.bad_gateway(request, f"the guard answered {status}")
            else:
                changed = (bool(answer.get("blocked"))
                           or ("id" in answer and answer.get("id") != account)
                           or (revision is not None and answer.get("revision") is not None
                               and answer.get("revision") != revision))
                if changed:
                    self.sessions.end(token)
                    account = None
                else:
                    permissions = answer.get("permissions") if isinstance(answer.get("permissions"), list) else []
        if account is None:
            if request.method in ("GET", "HEAD") and "text/html" in request.headers.get("Accept", ""):
                raise web.HTTPSeeOther("/luntu/login")
            return web.Response(status=401, headers={"Cache-Control": "no-store"})
        if not self.actor_key:
            print("luntu-gate: the actor key is not configured", flush=True)
            return self.bad_gateway(request, "the actor key is not configured")
        try:
            actor_token = actor.issue(self.actor_key, account, permissions)
        except ValueError as exc:
            print(f"luntu-gate: cannot issue an actor token: {exc}", flush=True)
            return self.bad_gateway(request, "the guard answered unexpected account permissions")
        if not same_origin(request.headers, request.scheme, request.host, request.method):
            return web.Response(status=403)
        return account, actor_token

    def with_password(self, path: str):
        """Serve a request with a password or a shown secret from the guard: Luntu, which serves the pages, never sees it."""
        async def handle(request):
            entry = await self.signed_in(request)
            if isinstance(entry, web.StreamResponse):
                return entry
            no_store = {"Cache-Control": "no-store"}
            if request.method != "POST":
                return web.json_response({"error": "Use POST."}, status=405, headers={**no_store, "Allow": "POST"})
            # A reset sends no body.
            length = request.content_length if request.body_exists else 0
            if length is None or length > MAX_FORM_BYTES:
                return web.json_response({"error": "The request is too large."}, status=413, headers=no_store)
            try:
                body = json.loads(await request.content.readexactly(length)) if length else {}
            except (asyncio.IncompleteReadError, ValueError):
                body = None
            if not isinstance(body, dict):
                return web.json_response({"error": "The body must be a JSON object."}, status=400, headers=no_store)
            target = path.replace("{id}", quote(request.match_info.get("id", ""), safe=""))
            try:
                status, answer = await self.guard_client.with_password(target, body, *entry)
            except GuardUnavailable as exc:
                print(f"luntu-gate: {path} failed: {exc}", flush=True)
                return web.json_response({"error": "The command guard is not answering right now."}, status=502,
                                         headers=no_store)
            return web.json_response(answer, status=status, headers=no_store)
        return handle

    async def forward(self, request):
        # Only a path below the app prefix, never an absolute address, may follow Luntu's address.
        if not request.raw_path.startswith(BASE_PATH + "/"):
            return web.Response(status=404)
        upstream = request.raw_path[len(BASE_PATH):]
        if not upstream.startswith("/") or upstream.startswith("//"):
            return web.Response(status=400)
        entry = await self.signed_in(request)
        if isinstance(entry, web.StreamResponse):
            return entry
        account, actor_token = entry
        if request.headers.get("Upgrade"):
            return web.Response(status=501, text="WebSocket connections are not forwarded.")

        body = request.content if request.body_exists else None
        response = None
        try:
            async with self.client.request(request.method, BACKEND + upstream, headers=forwarded_headers(
                    request.headers, account, self.key, actor_token), data=body, allow_redirects=False) as reply:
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
            print(f"luntu-gate: upstream request failed: {error!r}", flush=True)
            if response is not None and response.prepared:
                # The answer has begun; ending the connection is the only way to tell the browser it is incomplete.
                if request.transport is not None:
                    request.transport.close()
                return response
            if "text/html" in request.headers.get("Accept", ""):
                return page(error_page(502, "502 — The ferry lost the mainland",
                                       "Luntu is not answering right now. The dockmaster is checking the rope.",
                                       str(error)), status=502)
            return web.Response(status=502, text="Luntu is not answering right now.", content_type="text/plain")

    async def root(self, request):
        raise web.HTTPSeeOther("/luntu/")

    def application(self):
        app = web.Application(client_max_size=0)
        app.cleanup_ctx.append(self.start_client)
        app.router.add_route("GET", "/", self.root)
        app.router.add_route("GET", "/luntu", self.root)
        app.router.add_route("GET", "/luntu/favicon.svg", self.favicon)
        app.router.add_route("GET", "/luntu/login", self.sign_in)
        app.router.add_route("POST", "/luntu/login", self.sign_in)
        app.router.add_route("GET", "/luntu/logout", self.sign_out)
        app.router.add_route("GET", "/luntu/health", self.health)
        app.router.add_route("GET", "/luntu/api/restore-status", self.restore_status)
        for path, target in PASSWORD_PATHS.items():
            app.router.add_route("*", BASE_PATH + path, self.with_password(target))
        app.router.add_post(BASE_PATH + ACCOUNTS_PATH, self.with_password(NEW_ACCOUNT_PATH))
        app.router.add_route("*", "/{tail:.*}", self.forward)
        return app


def application(key: bytes, sessions=None, guard=None, actor_key: bytes = b""):
    return Gate(key, sessions, guard, actor_key).application()


def main() -> int:
    try:
        key = SIGNING_KEY_FILE.read_bytes().rstrip(b"\r\n")
    except OSError as error:
        print(f"luntu-gate: cannot read the signing key: {error}", file=sys.stderr)
        return 1
    if len(key) < 16:
        print("luntu-gate: the signing key is shorter than 16 bytes.", file=sys.stderr)
        return 1
    try:
        actor_key = ACTOR_KEY_FILE.read_bytes().rstrip(b"\r\n")
    except OSError as error:
        print(f"luntu-gate: cannot read the actor key: {error}", file=sys.stderr)
        return 1
    if len(actor_key) < 16:
        print("luntu-gate: the actor key is shorter than 16 bytes.", file=sys.stderr)
        return 1
    print(f"luntu-gate: forwarding to {BACKEND} via {GUARD}", flush=True)
    sessions = Sessions(path=SESSIONS_FILE)
    web.run_app(application(key, sessions, actor_key=actor_key), port=LISTEN_PORT, access_log=None, print=None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
