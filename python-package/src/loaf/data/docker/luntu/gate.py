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
import json
import os
import tempfile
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
# Sessions outlive a gate container restart: tokens and wall-clock expiry live on this volume, owner-only.
SESSIONS_FILE = Path(os.environ.get("LOAF_RESEARCH_UI_SESSIONS", "/gate/sessions.json"))
LISTEN_PORT = 7860
# The app lives below this path so the session cookie, scoped to the same path, is not sent to other services on the
# local host. Cookies ignore ports, and a path is the only scope the browser offers on one host name.
BASE_PATH = "/loaf"
COOKIE_PATH = BASE_PATH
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
<link rel="icon" href="/loaf/favicon.svg" type="image/svg+xml">
<style>%STYLE%</style><script>%SCRIPT%</script></head>
<body><button id="theme" type="button" hidden></button>
<main><div class="art">%ART%</div><div class="panel"><h1>Luntu</h1>
<p class="lead">Sign in with the account that the loaf administrator gave you.</p>%MESSAGE%
<form method="post" action="/loaf/login"><label>Account <input name="account" autocomplete="username" required
autofocus></label><label>Password <input name="password" type="password" autocomplete="current-password" required>
</label><button class="go" type="submit">Sign in</button></form></div></main></body></html>
"""
LOGIN_PAGE = LOGIN_PAGE.replace("%STYLE%", LOGIN_STYLE).replace("%SCRIPT%", LOGIN_SCRIPT).replace("%ART%", LOGIN_ART)
ERROR_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark"><title>%TITLE% · Luntu</title>
<link rel="icon" href="/loaf/favicon.svg" type="image/svg+xml">
<style>%STYLE%</style><script>%SCRIPT%</script></head>
<body><button id="theme" type="button" hidden></button>
<main><div class="art">%ART%</div><div class="panel"><div class="muted small">HTTP %STATUS%</div><h1>%TITLE%</h1>
<p class="lead">%MESSAGE%</p><div class="detail">%DETAIL%</div>
<a class="go" href="/loaf/">Back to the dock</a></div></main></body></html>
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
    """Random session tokens bound to one account until a wall-clock expiry; optionally saved across gate restarts."""

    def __init__(self, clock=time.time, path: Path | None = None):
        self.clock = clock
        self.path = path
        self.tokens: dict[str, tuple[str, float]] = {}
        if path is not None:
            self.load()

    def load(self) -> None:
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            return
        if not isinstance(stored, dict):
            return
        now = self.clock()
        for token, entry in stored.items():
            if (isinstance(token, str) and isinstance(entry, list) and len(entry) == 2
                    and isinstance(entry[0], str) and isinstance(entry[1], (int, float))
                    and not isinstance(entry[1], bool) and entry[1] > now):
                self.tokens[token] = (entry[0], float(entry[1]))

    def save(self) -> None:
        if self.path is None:
            return
        now = self.clock()
        self.tokens = {token: entry for token, entry in self.tokens.items() if entry[1] > now}
        data = {token: [account, expires] for token, (account, expires) in self.tokens.items()}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", dir=self.path.parent, prefix=".sessions-", delete=False,
                                             encoding="utf-8") as handle:
                json.dump(data, handle)
                temporary = Path(handle.name)
            temporary.chmod(0o600)
            temporary.replace(self.path)
        except OSError as error:
            print(f"research-ui-gate: cannot save sessions: {error}", file=sys.stderr, flush=True)

    def create(self, account: str) -> str:
        now = self.clock()
        self.tokens = {token: entry for token, entry in self.tokens.items() if entry[1] > now}
        if len(self.tokens) >= MAX_SESSIONS:
            # The oldest session gives way, so that sign-ins cannot exhaust memory.
            del self.tokens[min(self.tokens, key=lambda token: self.tokens[token][1])]
        token = secrets.token_urlsafe(32)
        self.tokens[token] = (account, now + SESSION_SECONDS)
        self.save()
        return token

    def account(self, token: str | None) -> str | None:
        entry = self.tokens.get(token) if token else None
        if entry is None:
            return None
        if entry[1] <= self.clock():
            self.tokens.pop(token, None)
            self.save()
            return None
        return entry[0]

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
    return LOGIN_PAGE.replace("%MESSAGE%", f'<p class="error" role="alert">{html.escape(message)}</p>' if message else "")


# --- The server --- (RUI-4)
def application(accounts: dict[str, str], key: bytes, sessions=None):
    from aiohttp import ClientSession, ClientTimeout, DummyCookieJar, web

    from aiohttp import ClientError

    sessions = sessions if sessions is not None else Sessions()
    # A few sign-ins at a time; more are refused at once instead of queueing everybody behind them.
    sign_ins = asyncio.Semaphore(MAX_SIGN_INS)
    # Unknown accounts cost the same hashing as known ones, so the answer time does not reveal the account names.
    dummy = hash_password(secrets.token_urlsafe(18))

    def page(text: str, status: int = 200):
        return web.Response(text=text, status=status, content_type="text/html",
                            headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                                     "Content-Security-Policy": LOGIN_CSP, "Referrer-Policy": "same-origin",
                                     "X-Content-Type-Options": "nosniff"})

    async def favicon(request):
        return web.Response(text=FAVICON, content_type="image/svg+xml",
                            headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"})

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
        response = web.Response(status=303, headers={"Location": "/loaf/", "Cache-Control": "no-store"})
        response.set_cookie(COOKIE, sessions.create(account), max_age=SESSION_SECONDS, path=COOKIE_PATH, httponly=True,
                            samesite="Strict")
        return response

    async def sign_out(request):
        sessions.end(request.cookies.get(COOKIE))
        response = web.Response(status=303, headers={"Location": "/loaf/login", "Cache-Control": "no-store"})
        response.del_cookie(COOKIE, path=COOKIE_PATH)
        return response

    async def health(request):
        try:
            async with client.get(BACKEND + "/", timeout=ClientTimeout(total=4)) as reply:
                # Luntu answers 401 without the signed headers; any answer below 500 shows that it is up.
                return web.Response(status=200 if reply.status < 500 else 503)
        except Exception:
            return web.Response(status=503)

    async def forward(request):
        # Only a path below the app prefix, never an absolute address, may follow Luntu's address.
        if not request.raw_path.startswith(BASE_PATH + "/"):
            return web.Response(status=404)
        upstream = request.raw_path[len(BASE_PATH):]
        if not upstream.startswith("/") or upstream.startswith("//"):
            return web.Response(status=400)
        account = sessions.account(request.cookies.get(COOKIE))
        if account is not None and account not in accounts:
            sessions.end(request.cookies.get(COOKIE))
            account = None
        if account is None:
            if request.method in ("GET", "HEAD") and "text/html" in request.headers.get("Accept", ""):
                raise web.HTTPSeeOther("/loaf/login")
            return web.Response(status=401, headers={"Cache-Control": "no-store"})
        if not same_origin(request.headers, request.scheme, request.host, request.method):
            return web.Response(status=403)
        if request.headers.get("Upgrade"):
            return web.Response(status=501, text="WebSocket connections are not forwarded.")

        body = request.content if request.body_exists else None
        response = None
        try:
            async with client.request(request.method, BACKEND + upstream, headers=forwarded_headers(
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
            if "text/html" in request.headers.get("Accept", ""):
                return page(error_page(502, "502 — The ferry lost the mainland",
                                       "Luntu is not answering right now. The dockmaster is checking the rope.",
                                       str(error)), status=502)
            return web.Response(status=502)

    async def start_client(app):
        nonlocal client
        # No cookie jar: sessions must never mix through the gate's own client.
        client = ClientSession(auto_decompress=False, cookie_jar=DummyCookieJar(),
                               timeout=ClientTimeout(total=None, sock_connect=10))
        yield
        await client.close()

    client = None
    async def root(request):
        raise web.HTTPSeeOther("/loaf/")

    app = web.Application(client_max_size=0)
    app.cleanup_ctx.append(start_client)
    app.router.add_route("GET", "/", root)
    app.router.add_route("GET", "/loaf", root)
    app.router.add_route("GET", "/loaf/favicon.svg", favicon)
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
    sessions = Sessions(path=SESSIONS_FILE)
    web.run_app(application(accounts, key, sessions), port=LISTEN_PORT, access_log=None, print=None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
