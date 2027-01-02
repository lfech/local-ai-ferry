# tests/test_luntu_gate.py - The sign-in gate of Luntu: guard sign-in, account checks, signed headers, streaming.
"""The gate (docker/luntu/gate.py) in front of Luntu.

The signing and header rules run everywhere. The forwarding tests need aiohttp, which the gate's image has: they run
the gate in-process against a stand-in backend and a stand-in luntu-guard, so they also run in a checkout that has
aiohttp installed (or inside the loaf/luntu image).
"""

import asyncio
import base64
import contextlib
import hashlib
import hmac
import importlib.util
import io
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest import mock

from loaf import actor, assets
from loaf.testgroups import optional

LUNTU = assets.DATA_DIR / "docker" / "luntu"
KEY = b"0123456789abcdef" * 4
ACTOR_KEY = b"0123456789abcdef" * 2
GUARD_KEY = "guard-key-0123456789abcdef"
HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None


def load_gate():
    spec = importlib.util.spec_from_file_location("luntu_gate_for_test", LUNTU / "gate.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class SigningTests(unittest.TestCase):
    def setUp(self):
        self.gate = load_gate()

    # The headers of the contract: account, Unix seconds and the lowercase hex HMAC-SHA256 of "ACCOUNT\nSECONDS".
    def test_the_signature_covers_account_and_time(self):
        headers = self.gate.sign_account("alice", KEY, now=1_800_000_000.9)
        self.assertEqual(headers["X-Loaf-Account"], "alice")
        self.assertEqual(headers["X-Loaf-Account-Time"], "1800000000")
        expected = hmac.new(KEY, b"alice\n1800000000", hashlib.sha256).hexdigest()
        self.assertEqual(headers["X-Loaf-Account-Signature"], expected)
        self.assertRegex(expected, r"[0-9a-f]{64}")
        # Another account, time or key gives another signature.
        for other in (self.gate.sign_account("bob", KEY, now=1_800_000_000), self.gate.sign_account("alice", KEY, now=1_800_000_001),
                      self.gate.sign_account("alice", KEY[::-1], now=1_800_000_000)):
            self.assertNotEqual(other["X-Loaf-Account-Signature"], expected)

    # The browser cannot choose its account or actor: every X-Loaf-* header of any spelling is replaced.
    def test_account_headers_from_the_browser_never_pass(self):
        browser = {"Host": "127.0.0.1:3002", "Accept": "*/*", "Cookie": "loaf_research_ui=abc",
                   "x-loaf-account": "root", "X-LOAF-ACCOUNT-SIGNATURE": "00", "X-Loaf-Account-Time": "1",
                   "X-Loaf-Account-Extra": "1", "x-loaf-actor": "forged", "X-Loaf-Other": "1",
                   "X-Forwarded-For": "1.2.3.4", "Authorization": "Basic x"}
        forwarded = self.gate.forwarded_headers(browser, "alice", KEY, actor_token="gate-token")
        self.assertEqual({name for name in forwarded if name.lower().startswith("x-loaf-account")},
                         {"X-Loaf-Account", "X-Loaf-Account-Time", "X-Loaf-Account-Signature"})
        self.assertEqual(forwarded["X-Loaf-Account"], "alice")
        self.assertNotEqual(forwarded["X-Loaf-Account-Time"], "1")
        self.assertEqual(forwarded["X-Loaf-Account-Signature"], hmac.new(
            KEY, f"alice\n{forwarded['X-Loaf-Account-Time']}".encode(), hashlib.sha256).hexdigest())
        self.assertEqual(forwarded[actor.ACTOR_HEADER], "gate-token")
        self.assertEqual({name for name in forwarded if not name.lower().startswith(("x-loaf-account", "x-loaf-actor"))},
                         {"Host", "Accept"})
        self.assertNotIn(actor.ACTOR_HEADER, self.gate.forwarded_headers(browser, "alice", KEY))

    def test_the_page_and_paths_are_luntu_s(self):
        self.assertIn("Luntu sign-in", self.gate.login_page())
        self.assertNotIn("MS-SWIFT", self.gate.login_page())

    def test_the_sign_in_page_has_a_theme_switch_and_its_picture_without_external_requests(self):
        text = self.gate.login_page()
        self.assertIn('id="theme"', text)
        self.assertIn("color-scheme:light dark", text)  # light-dark() follows the system preference
        self.assertIn("light-dark(", text)
        self.assertIn('"luntu-theme"', text)
        self.assertIn("<svg", text)
        self.assertNotRegex(text, r"(?i)(https?:)?//[a-z0-9.-]+\.[a-z]{2,}|@import|url\(\s*['\"]?https?")
        self.assertNotIn("src=", text)
        self.assertNotIn(' style="', text)
        self.assertNotIn(' onclick', text)
        # The error message appears only for a failed sign-in, escaped.
        self.assertNotIn('class="error"', text)
        self.assertIn("&lt;b&gt;", self.gate.login_page("<b>"))

    def test_the_gate_has_a_funny_html_error_page_in_the_luntu_style(self):
        text = self.gate.error_page(502, "502 — The ferry lost the mainland", "Luntu is <b>not</b> answering.", "detail <i>x</i>")
        self.assertIn("502 — The ferry lost the mainland", text)
        self.assertIn("HTTP 502", text)
        self.assertIn("&lt;b&gt;not&lt;/b&gt;", text)
        self.assertIn("&lt;i&gt;x&lt;/i&gt;", text)
        self.assertIn("color-scheme:light dark", text)
        self.assertIn("Back to the dock", text)
        self.assertIn(self.gate.LOGIN_STYLE, text)
        self.assertNotRegex(text, r"(?i)(https?:)?//[a-z0-9.-]+\.[a-z]{2,}|@import|url\(\s*['\"]?https?")

    def test_the_content_security_policy_allows_only_the_pages_own_inline_style_and_script(self):
        csp = self.gate.LOGIN_CSP
        self.assertIn("default-src 'none'", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertNotIn("unsafe-eval", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("img-src 'self'", csp)  # the tab icon; Chromium applies img-src (else default-src) to it
        self.assertNotRegex(csp, r"img-src[^;]*(\*|data:|https?:)")
        for part, directive in ((self.gate.LOGIN_STYLE, "style-src"), (self.gate.LOGIN_SCRIPT, "script-src")):
            digest = base64.b64encode(hashlib.sha256(part.encode()).digest()).decode()
            self.assertIn(f"{directive} 'sha256-{digest}'", csp)
            self.assertIn(part, self.gate.login_page())
        self.assertEqual(str(self.gate.SIGNING_KEY_FILE), "/run/secrets/research-ui-signing")
        self.assertEqual(str(self.gate.ACTOR_KEY_FILE), "/run/secrets/luntu-actor-key")
        self.assertEqual(self.gate.GUARD, "http://luntu-guard:8091")
        self.assertEqual(str(self.gate.GUARD_KEY_FILE), "/run/secrets/luntu-guard-key")
        self.assertFalse(hasattr(self.gate, "ACCOUNTS_FILE"))
        self.assertEqual(str(LUNTU / "gate.py"), str(assets.DATA_DIR / "docker/luntu/gate.py"))

    # The gate needs the signing and actor keys to start: a missing or short key stops it before it forwards anything.
    @unittest.skipUnless(HAS_AIOHTTP, "aiohttp is not installed; the gate's image has it.")
    def test_a_missing_or_short_signing_key_stops_the_gate(self):
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder, "key")
            actor_key = Path(folder, "actor-key")
            with mock.patch.object(self.gate, "SIGNING_KEY_FILE", key), \
                    mock.patch.object(self.gate, "ACTOR_KEY_FILE", actor_key), mock.patch("sys.stderr"):
                self.assertEqual(self.gate.main(), 1)
                key.write_text("short")
                self.assertEqual(self.gate.main(), 1)
                key.write_text(KEY.decode())
                self.assertEqual(self.gate.main(), 1)
                actor_key.write_text("short")
                self.assertEqual(self.gate.main(), 1)
                actor_key.write_text(ACTOR_KEY.decode())
                with mock.patch("aiohttp.web.run_app") as run:
                    self.assertEqual(self.gate.main(), 0)
                    run.assert_called_once()

    @unittest.skipUnless(HAS_AIOHTTP, "aiohttp is not installed; the gate's image has it.")
    def test_a_missing_or_short_actor_key_stops_the_gate_with_a_clear_error(self):
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder, "key")
            key.write_text(KEY.decode())
            actor_key = Path(folder, "actor-key")
            error = io.StringIO()
            with mock.patch.object(self.gate, "SIGNING_KEY_FILE", key), \
                    mock.patch.object(self.gate, "ACTOR_KEY_FILE", actor_key), mock.patch("sys.stderr", error):
                self.assertEqual(self.gate.main(), 1)
                self.assertIn("actor key", error.getvalue())
                error.seek(0)
                error.truncate(0)
                actor_key.write_text("short\n")
                self.assertEqual(self.gate.main(), 1)
                self.assertIn("actor key", error.getvalue())


class ActorTokenTests(unittest.TestCase):
    """Gate-issued actor tokens: account, permissions, signature, expiry and mismatch checks."""

    def test_actor_tokens_are_issued_verified_and_checked(self):
        token = actor.issue(ACTOR_KEY, "alice", ["r.run", "r.view"], now=1000)
        self.assertEqual(actor.verify(ACTOR_KEY, token, now=1030),
                         {"account": "alice", "permissions": ["r.run", "r.view"], "time": 1000})
        # A tampered signature or another key is refused.
        self.assertIsNone(actor.verify(ACTOR_KEY, token[:-1] + ("0" if token[-1] != "0" else "1"), now=1030))
        self.assertIsNone(actor.verify(b"another-key-0123456789abcdef", token, now=1030))
        # A token lives for ACTOR_TTL_SECONDS and refuses a future stamp beyond the clock skew.
        self.assertIsNone(actor.verify(ACTOR_KEY, token, now=1000 + actor.ACTOR_TTL_SECONDS + 1))
        self.assertIsNone(actor.verify(ACTOR_KEY, token, now=1000 - actor.ACTOR_SKEW_SECONDS - 1))
        # Changing the account in the payload breaks the signature, and another account keeps its own identity.
        encoded, signature = token.split(".")
        payload = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        forged = base64.urlsafe_b64encode(payload.replace(b'"alice"', b'"bob"')).rstrip(b"=").decode()
        self.assertIsNone(actor.verify(ACTOR_KEY, f"{forged}.{signature}", now=1030))
        bob = actor.verify(ACTOR_KEY, actor.issue(ACTOR_KEY, "bob", ["r.view"], now=1000), now=1030)
        self.assertEqual((bob["account"], bob["permissions"]), ("bob", ["r.view"]))
        with self.assertRaises(ValueError):
            actor.issue(ACTOR_KEY, "not an account", [])


class GateAccountTests(unittest.TestCase):
    """The gate runs unprivileged against the guard; its sessions and key files survive restarts (RUI-2, RUI-3, CFG-5)."""

    def setUp(self):
        self.gate = load_gate()

    def test_compose_gives_the_gate_the_guard_and_its_key_only(self):
        text = (assets.DATA_DIR / "compose.yml").read_text(encoding="utf-8")
        gate = text.split("  luntu-gate:\n")[1].split("\n  research-worker:")[0]
        self.assertIn("cap_drop: [ALL]", gate)
        self.assertNotIn("cap_add", gate)
        self.assertNotIn('"0:0"', gate)
        self.assertIn("host_ip: 127.0.0.1", gate)
        self.assertIn("LOAF_RESEARCH_UI_SESSIONS: /gate/sessions.json", gate)
        self.assertIn("- gate-sessions:/gate", gate)
        self.assertIn("LOAF_RESEARCH_UI_GUARD: http://luntu-guard:8091", gate)
        self.assertIn("subpath: secrets/gate", gate)
        self.assertNotIn("research-ui-accounts", gate)

    def test_the_gate_key_file_is_the_guards_mount_name_in_the_gate_secret_folder(self):
        from loaf import luntu
        self.assertEqual(luntu.SECRET_FILES["gate"]["luntu-guard-key"], "luntu-gate-key")
        self.assertEqual(luntu.SECRET_FILES["luntu"]["luntu-guard-key"], "luntu-guard-key")
        self.assertEqual(self.gate.GUARD_KEY_FILE, Path("/run/secrets/luntu-guard-key"))

    def test_sessions_are_kept_across_a_gate_restart_in_an_owner_only_file_with_the_revision(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "sessions.json")
            now = [1000.0]
            clock = lambda: now[0]
            first = self.gate.Sessions(clock=clock, path=path)
            token = first.create("acct-1", 3)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            second = self.gate.Sessions(clock=clock, path=path)
            self.assertEqual(second.account(token), "acct-1")
            self.assertEqual(second.entry(token), ("acct-1", 3))
            now[0] += self.gate.SESSION_SECONDS
            third = self.gate.Sessions(clock=clock, path=path)
            self.assertIsNone(third.account(token))
            second.end(token)
            self.assertIsNone(self.gate.Sessions(clock=clock, path=path).account(token))

    def test_old_two_field_sessions_still_load(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "sessions.json")
            path.write_text('{"token": ["alice", 2000.0]}', encoding="utf-8")
            sessions = self.gate.Sessions(clock=lambda: 1000.0, path=path)
            self.assertEqual(sessions.account("token"), "alice")
            self.assertEqual(sessions.entry("token"), ("alice", None))

    def test_the_openlit_gate_forwards_only_its_own_cookies(self):
        source = (assets.DATA_DIR / "docker/insight-openlit-app/gate.js").read_text(encoding="utf-8")
        self.assertIn("function ownCookies(header)", source)
        self.assertIn("next-auth", source)
        self.assertNotIn("request.headers.cookie;", source)
        self.assertEqual(source.count("ownCookies(request.headers.cookie)"), 2)
        # No request reaches Next.js 14's image optimizer: only OpenLIT's own images are served, directly.
        self.assertIn('if (!read || path !== "/_next/image" || !ownImage.test(image)) return response.writeHead(404).end();',
                      source)
        self.assertIn("target = new URL(image, backend);", source)


# RUI-2, RUI-4
@unittest.skipUnless(HAS_AIOHTTP, "aiohttp is not installed; the gate's image has it.")
class ForwardingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer

        self.gate = load_gate()
        self.seen = []
        self.guard_seen = []
        self.accounts = {
            "alice": {"id": "alice", "name": "alice", "permissions": ["r.view", "r.run"], "blocked": False, "revision": 1},
            "bob": {"id": "bob", "name": "bob", "permissions": ["r.view"], "blocked": False, "revision": 1},
        }
        self.passwords = {"alice": "right", "bob": "right"}

        async def guard_sign_in(request):
            body = await request.json()
            self.guard_seen.append((request.method, request.path, dict(request.headers), body))
            if request.headers.get("Authorization") != f"Bearer {GUARD_KEY}":
                return web.json_response({"error": "bad guard key"}, status=401)
            account = self.accounts.get(body.get("name"))
            if account is None or self.passwords.get(body.get("name")) != body.get("password"):
                return web.json_response({"error": "wrong"}, status=401)
            if account.get("blocked"):
                return web.json_response({"error": "blocked"}, status=403)
            return web.json_response(account)

        async def guard_account(request):
            identifier = request.match_info["id"]
            self.guard_seen.append((request.method, request.path, dict(request.headers), None))
            if request.headers.get("Authorization") != f"Bearer {GUARD_KEY}":
                return web.json_response({"error": "bad guard key"}, status=401)
            account = next((entry for entry in self.accounts.values() if entry["id"] == identifier), None)
            if account is None:
                return web.json_response({"error": "no such account"}, status=404)
            return web.json_response(account)

        guard_app = web.Application()
        guard_app.router.add_post("/auth/sign-in", guard_sign_in)
        guard_app.router.add_get("/auth/accounts/{id}", guard_account)

        async def guard_password(request):
            self.guard_seen.append((request.method, request.path, dict(request.headers), await request.json()))
            return web.json_response(self.password_answer[0], status=self.password_answer[1])
        self.password_answer = ({"ok": True}, 200)
        for path in ("/auth/accounts", "/auth/accounts/{id}/password", "/auth/password", "/auth/secrets/seal", "/auth/secrets/{id}/show"):
            guard_app.router.add_post(path, guard_password)

        async def guard_restore_status(request):
            self.guard_seen.append((request.method, request.path, dict(request.headers), None))
            if request.headers.get("Authorization") != f"Bearer {GUARD_KEY}":
                return web.json_response({"error": "bad guard key"}, status=401)
            return web.json_response(self.restore_status)
        self.restore_status = {"restoring": True, "title": "Restoring x", "progress": "Replacing", "result": None,
                               "error": None}
        guard_app.router.add_get("/auth/restore-status", guard_restore_status)
        self.guard_server = TestServer(guard_app)
        await self.guard_server.start_server()

        async def close_guard():
            if self.guard_server is not None:
                await self.guard_server.close()
                self.guard_server = None
        self.addAsyncCleanup(close_guard)

        key_folder = tempfile.TemporaryDirectory(prefix="loaf-gate-key-")
        self.addCleanup(key_folder.cleanup)
        self.guard_key_file = Path(key_folder.name, "luntu-guard-key")
        self.guard_key_file.write_text(GUARD_KEY + "\n", encoding="utf-8")
        self.actor_key_file = Path(key_folder.name, "luntu-actor-key")
        self.actor_key_file.write_bytes(ACTOR_KEY + b"\n")
        self.gate.GUARD = f"http://127.0.0.1:{self.guard_server.port}"
        self.gate.GUARD_KEY_FILE = self.guard_key_file
        self.gate.ACTOR_KEY_FILE = self.actor_key_file

        async def echo(request):
            self.seen.append(dict(request.headers))
            return web.json_response({"headers": dict(request.headers)}, status=200 if request.headers.get("X-Loaf-Account") else 401)

        async def events(request):
            response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await response.prepare(request)
            for number in range(3):
                await response.write(f"data: {number}\n\n".encode())
                await asyncio.sleep(0.05)
            return response

        backend = web.Application()
        backend.router.add_get("/api/events", events)
        backend.router.add_route("*", "/{tail:.*}", echo)
        self.backend = TestServer(backend)
        await self.backend.start_server()
        patcher = mock.patch.object(self.gate, "BACKEND", f"http://127.0.0.1:{self.backend.port}")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(TestServer(self.gate.application(KEY, actor_key=ACTOR_KEY)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.addAsyncCleanup(self.backend.close)

    async def sign_in(self, account="alice", password="right"):
        reply = await self.client.post("/luntu/login", data={"account": account, "password": password}, allow_redirects=False)
        self.assertEqual(reply.status, 303)
        return reply.cookies

    async def test_the_favicon_is_public_fixed_and_the_same_as_the_apps(self):
        reply = await self.client.get("/luntu/favicon.svg", allow_redirects=False)  # no session
        self.assertEqual((reply.status, reply.content_type), (200, "image/svg+xml"))
        self.assertIn("max-age", reply.headers["Cache-Control"])
        self.assertEqual(reply.headers["X-Content-Type-Options"], "nosniff")
        text = await reply.text()
        self.assertEqual(text, self.gate.FAVICON)
        self.assertTrue(text.startswith("<svg") and "<script" not in text and "href" not in text)
        self.assertEqual(self.seen, [])  # the gate answers itself; nothing reaches Luntu
        app_icon = LUNTU / "web" / "static" / "favicon.svg"
        self.assertEqual(app_icon.read_text(), self.gate.FAVICON)
        self.assertIn('<link rel="icon" href="/luntu/favicon.svg"', await (await self.client.get("/luntu/login")).text())
        # Only that path is public: a POST or another file still needs the session.
        self.assertEqual((await self.client.post("/luntu/favicon.svg", allow_redirects=False)).status, 401)
        self.assertEqual((await self.client.get("/luntu/favicon.ico", allow_redirects=False)).status, 401)

    # CFG-9: a password or a shown secret passes from the browser to the guard; the web app never gets the request.
    async def test_requests_with_a_password_go_to_the_guard_and_never_to_luntu(self):
        for path in self.gate.PASSWORD_PATHS:
            self.assertEqual((await self.client.post("/luntu" + path, json={"password": "x"})).status, 401)
        cookies = await self.sign_in()
        for path, target in (("me/password", "/auth/password"), ("system/secrets/seal", "/auth/secrets/seal"),
                             ("system/secrets/terminal-key/show", "/auth/secrets/terminal-key/show"),
                             ("accounts/bob/password", "/auth/accounts/bob/password"), ("accounts", "/auth/accounts")):
            with self.subTest(path=path):
                url, body = f"/luntu/api/{path}", {"password": "Correct-Horse-1"}
                for headers in ({"Origin": "http://localhost:3000"}, {"Sec-Fetch-Site": "same-site"}):
                    self.assertEqual((await self.client.post(url, json=body, cookies=cookies, headers=headers)).status, 403)
                self.assertEqual((await self.client.post(url, json={"password": "x" * 5000}, cookies=cookies)).status, 413)
                self.assertEqual((await self.client.post(url, data="[1]", cookies=cookies)).status, 400)
                if path != "accounts":
                    self.assertEqual((await self.client.get(url, cookies=cookies)).status, 405)
                self.assertFalse([call for call in self.guard_seen if call[1] == target])
                # The browser's own account headers do not count here either.
                reply = await self.client.post(url, json=body, cookies=cookies, headers={"X-Loaf-Account": "root"})
                self.assertEqual((reply.status, await reply.json(), reply.headers["Cache-Control"]),
                                 (200, {"ok": True}, "no-store"))
                call = self.guard_seen[-1]
                self.assertEqual((call[1], call[3], call[2]["X-Loaf-Account"]), (target, body, "alice"))
                self.assertEqual(call[2]["Authorization"], f"Bearer {GUARD_KEY}")
                self.assertEqual(actor.verify(ACTOR_KEY, call[2][actor.ACTOR_HEADER])["account"], "alice")
        reply = await self.client.post("/luntu/api/accounts/bob/password", cookies=cookies)
        self.assertEqual((reply.status, self.guard_seen[-1][3]), (200, {}))
        self.password_answer = ({"error": "Too many wrong passwords."}, 429)
        reply = await self.client.post("/luntu/api/me/password", json={}, cookies=cookies)
        self.assertEqual((reply.status, await reply.json()), self.password_answer[::-1])
        self.assertEqual(self.seen, [])
        # The list of accounts still comes from Luntu.
        await self.client.get("/luntu/api/accounts", cookies=cookies)
        self.assertEqual(len(self.seen), 1)

    async def test_a_sign_in_tells_the_app_that_it_is_new(self):
        reply = await self.client.post("/luntu/login", data={"account": "alice", "password": "right"}, allow_redirects=False)
        self.assertEqual((reply.status, reply.headers["Location"]), (303, "/luntu/?signed-in"))

    @optional("extended")
    async def test_only_signed_in_requests_reach_luntu_and_carry_the_signed_account(self):
        reply = await self.client.get("/luntu/api/me")
        self.assertEqual(reply.status, 401)
        self.assertEqual(self.seen, [])
        with mock.patch.object(self.gate, "FAILURE_DELAY", 0):
            bad = await self.client.post("/luntu/login", data={"account": "alice", "password": "wrong"})
        self.assertEqual(bad.status, 401)
        self.assertIn("Luntu sign-in", await bad.text())
        self.assertIn("The account or the password is wrong.", await bad.text())
        self.assertEqual(bad.headers["Content-Security-Policy"], self.gate.LOGIN_CSP)
        # "no-referrer" would make the browser send "Origin: null" with the form and the gate would refuse it.
        self.assertEqual(bad.headers["Referrer-Policy"], "same-origin")
        cookies = await self.sign_in()
        # The browser's own account headers are replaced by the signed ones of the session's account.
        reply = await self.client.get("/luntu/api/me", cookies=cookies, headers={
            "X-Loaf-Account": "root", "X-Loaf-Account-Signature": "forged", "X-Loaf-Account-Time": "1",
            "X-Loaf-Actor": "forged"})
        self.assertEqual(reply.status, 200)
        received = {name.lower(): value for name, value in (await reply.json())["headers"].items()}
        self.assertEqual(received["x-loaf-account"], "alice")
        self.assertEqual(received["x-loaf-account-signature"], hmac.new(
            KEY, f"alice\n{received['x-loaf-account-time']}".encode(), hashlib.sha256).hexdigest())
        self.assertNotEqual(received["x-loaf-actor"], "forged")
        claims = actor.verify(ACTOR_KEY, received["x-loaf-actor"])
        self.assertIsNotNone(claims)
        self.assertEqual(claims["account"], "alice")
        self.assertEqual(sorted(claims["permissions"]), ["r.run", "r.view"])
        self.assertNotIn("cookie", received)
        self.assertEqual(len(self.seen), 1)
        # The guard got the sign-in form as JSON with the gate's bearer key, and the account check by id.
        sign_in_call = [call for call in self.guard_seen if call[1] == "/auth/sign-in"][-1]
        self.assertEqual(sign_in_call[3], {"name": "alice", "password": "right"})
        self.assertEqual(sign_in_call[2]["Authorization"], f"Bearer {GUARD_KEY}")
        account_call = next(call for call in self.guard_seen if call[1] == "/auth/accounts/alice")
        self.assertEqual(account_call[2]["Authorization"], f"Bearer {GUARD_KEY}")
        # Signing out ends the session.
        await self.client.get("/luntu/logout", cookies=cookies, allow_redirects=False)
        self.assertEqual((await self.client.get("/luntu/api/me", cookies=cookies)).status, 401)

    async def test_the_session_is_bound_to_the_account_id_not_its_name(self):
        self.accounts["dana"] = {"id": "acct-dana", "name": "dana", "permissions": ["r.view"], "blocked": False, "revision": 4}
        self.passwords["dana"] = "right"
        cookies = await self.sign_in("dana")
        reply = await self.client.get("/luntu/api/me", cookies=cookies)
        self.assertEqual(reply.status, 200)
        received = {name.lower(): value for name, value in (await reply.json())["headers"].items()}
        self.assertEqual(received["x-loaf-account"], "acct-dana")
        self.assertEqual(received["x-loaf-account-signature"], hmac.new(
            KEY, f"acct-dana\n{received['x-loaf-account-time']}".encode(), hashlib.sha256).hexdigest())
        claims = actor.verify(ACTOR_KEY, received["x-loaf-actor"])
        self.assertEqual((claims["account"], claims["permissions"]), ("acct-dana", ["r.view"]))
        self.assertTrue(any(call[1] == "/auth/accounts/acct-dana" for call in self.guard_seen))

    async def test_a_blocked_changed_or_deleted_account_ends_the_session(self):
        cookies = await self.sign_in()
        self.assertEqual((await self.client.get("/luntu/api/me", cookies=cookies)).status, 200)
        self.accounts["alice"]["blocked"] = True
        self.assertEqual((await self.client.get("/luntu/api/me", cookies=cookies)).status, 401)
        self.accounts["alice"]["blocked"] = False
        self.assertEqual((await self.client.get("/luntu/api/me", cookies=cookies)).status, 401)  # the session ended
        cookies = await self.sign_in()
        self.accounts["alice"]["revision"] = 2
        self.assertEqual((await self.client.get("/luntu/api/me", cookies=cookies)).status, 401)
        self.accounts["alice"]["revision"] = 1
        cookies = await self.sign_in()
        del self.accounts["alice"]
        self.assertEqual((await self.client.get("/luntu/api/me", cookies=cookies)).status, 401)

    # A failed sign-in keeps its slot through the pause, so parallel guesses beyond the slots get 429 (RUI-4).
    @optional("extended")
    async def test_a_failed_sign_in_holds_its_slot_through_the_delay(self):
        wrong = {"account": "alice", "password": "wrong"}
        with mock.patch.object(self.gate, "FAILURE_DELAY", 0.5):
            replies = await asyncio.gather(*(self.client.post("/luntu/login", data=wrong)
                                             for _ in range(self.gate.MAX_SIGN_INS)))
            self.assertEqual({reply.status for reply in replies}, {401})
            held = [asyncio.ensure_future(self.client.post("/luntu/login", data=wrong))
                    for _ in range(self.gate.MAX_SIGN_INS)]
            await asyncio.sleep(0.2)
            extra = await self.client.post("/luntu/login", data=wrong)
            self.assertEqual(extra.status, 429)
            self.assertEqual({reply.status for reply in await asyncio.gather(*held)}, {401})

    async def test_after_login_failures_the_account_is_locked_without_reaching_the_guard(self):
        wrong = {"account": "alice", "password": "wrong"}
        with mock.patch.object(self.gate, "FAILURE_DELAY", 0), \
                mock.patch.object(self.gate, "LOGIN_FAILURES", 5):
            for _ in range(5):
                self.assertEqual((await self.client.post("/luntu/login", data=wrong)).status, 401)
            calls = len([call for call in self.guard_seen if call[1] == "/auth/sign-in"])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                locked = await self.client.post("/luntu/login", data=wrong)
            self.assertEqual(locked.status, 401)
            self.assertIn("The account or the password is wrong.", await locked.text())
            self.assertIn("failed sign-in for 'alice'", out.getvalue())
            self.assertEqual(len([call for call in self.guard_seen if call[1] == "/auth/sign-in"]), calls)
            # Another account is unaffected by alice's lock.
            self.assertEqual((await self.client.post("/luntu/login", data={"account": "bob", "password": "wrong"})).status, 401)
            self.assertEqual(len([call for call in self.guard_seen if call[1] == "/auth/sign-in"]), calls + 1)

    async def test_a_successful_sign_in_clears_the_failures_of_the_account(self):
        wrong = {"account": "alice", "password": "wrong"}
        with mock.patch.object(self.gate, "FAILURE_DELAY", 0), \
                mock.patch.object(self.gate, "LOGIN_FAILURES", 2):
            self.assertEqual((await self.client.post("/luntu/login", data=wrong)).status, 401)
            await self.sign_in()
            self.assertEqual((await self.client.post("/luntu/login", data=wrong)).status, 401)
            self.assertEqual((await self.client.post("/luntu/login", data=wrong)).status, 401)
            calls = len([call for call in self.guard_seen if call[1] == "/auth/sign-in"])
            self.assertEqual(calls, 4)
            self.assertEqual((await self.client.post("/luntu/login", data=wrong)).status, 401)
            self.assertEqual(len([call for call in self.guard_seen if call[1] == "/auth/sign-in"]), calls)

    async def test_a_missing_actor_key_answers_502(self):
        from aiohttp.test_utils import TestClient, TestServer

        client = TestClient(TestServer(self.gate.application(KEY)))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        reply = await client.post("/luntu/login", data={"account": "alice", "password": "right"}, allow_redirects=False)
        self.assertEqual(reply.status, 303)
        reply = await client.get("/luntu/api/me", cookies=reply.cookies, headers={"Accept": "text/html"})
        self.assertEqual(reply.status, 502)
        self.assertIn("actor key", await reply.text())
        self.assertEqual(self.seen, [])

    # The request handling's refusals: nothing reaches Luntu.
    async def test_refused_requests_never_reach_luntu(self):
        cookies = await self.sign_in()
        cross = await self.client.post("/luntu/api/job", cookies=cookies, headers={"Origin": "http://evil.example"})
        self.assertEqual(cross.status, 403)
        site = await self.client.get("/luntu/api/me", cookies=cookies, headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(site.status, 403)
        forged = await self.client.post("/luntu/login", data={"account": "alice", "password": "right"},
                                        headers={"Origin": "http://evil.example"})
        self.assertEqual(forged.status, 403)
        large = await self.client.post("/luntu/login", data={"account": "a", "password": "x" * 5000})
        self.assertEqual(large.status, 413)
        upgrade = await self.client.get("/luntu/ws", cookies=cookies, headers={"Upgrade": "websocket", "Connection": "Upgrade"})
        self.assertEqual(upgrade.status, 501)
        self.assertEqual(self.seen, [])

    # The pause after a refusal is the same for both; test_the_gate_s_limits_and_its_sign_in_log checks its length.
    @optional("extended")
    async def test_an_unknown_account_and_a_wrong_password_look_alike(self):
        with mock.patch.object(self.gate, "FAILURE_DELAY", 0):
            replies = [await self.client.post("/luntu/login", data={"account": name, "password": "wrong"})
                       for name in ("alice", "nobody")]
        self.assertEqual([reply.status for reply in replies], [401, 401])
        self.assertEqual(await replies[0].text(), await replies[1].text())
        self.assertNotIn("loaf_research_ui_", "".join(reply.headers.get("Set-Cookie", "") for reply in replies))

    async def test_a_browser_without_a_session_is_sent_to_the_sign_in_and_cookies_stay_behind(self):
        page = await self.client.get("/luntu/", headers={"Accept": "text/html"}, allow_redirects=False)
        self.assertEqual((page.status, page.headers["Location"]), (303, "/luntu/login"))
        self.assertEqual((await self.client.get("/luntu/login")).headers["X-Frame-Options"], "DENY")
        self.assertEqual((await self.client.get("/luntu/login")).headers["Content-Security-Policy"], self.gate.LOGIN_CSP)
        cookies = await self.sign_in()
        cookie = next(iter(cookies.values()))
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Strict")
        self.assertEqual(cookie["path"], "/luntu")
        # The path keeps the session cookie away from other local services; outside the prefix nothing reaches Luntu.
        redirect = await self.client.get("/", allow_redirects=False)
        self.assertEqual((redirect.status, redirect.headers["Location"]), (303, "/luntu/"))
        self.assertEqual((await self.client.get("/api/me", cookies=cookies)).status, 404)
        self.assertEqual(self.seen, [])

    # RUI-4: 12 h sessions, 4 sign-ins at a time, a 1 s pause after a failure, and every sign-in in the log.
    async def test_the_gate_s_limits_and_its_sign_in_log(self):
        self.assertEqual((self.gate.SESSION_SECONDS, self.gate.MAX_SIGN_INS, self.gate.FAILURE_DELAY), (12 * 3600, 4, 1.0))
        out = io.StringIO()
        with mock.patch.object(self.gate, "FAILURE_DELAY", 0), contextlib.redirect_stdout(out):
            await self.client.post("/luntu/login", data={"account": "alice", "password": "wrong"})
            await self.sign_in()
        self.assertIn("failed sign-in for 'alice'", out.getvalue())
        self.assertIn("alice signed in", out.getvalue())

    async def test_an_unreachable_luntu_answers_502(self):
        cookies = await self.sign_in()
        await self.backend.close()
        self.assertEqual((await self.client.get("/luntu/api/me", cookies=cookies)).status, 502)

    async def test_an_unreachable_guard_answers_502_in_plain_and_html(self):
        cookies = await self.sign_in()
        await self.guard_server.close()
        self.guard_server = None
        reply = await self.client.get("/luntu/api/me", cookies=cookies)
        self.assertEqual(reply.status, 502)
        self.assertIn("command guard", await reply.text())
        html = await self.client.get("/luntu/", cookies=cookies, headers={"Accept": "text/html"}, allow_redirects=False)
        self.assertEqual(html.status, 502)
        self.assertIn("502 — The ferry lost the mainland", await html.text())

    # CTL-14: the browser asks how a restore goes without a session; the gate asks the guard with its own key.
    async def test_the_restore_status_needs_no_sign_in_and_is_the_guards_answer(self):
        reply = await self.client.get("/luntu/api/restore-status")
        self.assertEqual(reply.status, 200)
        self.assertEqual(await reply.json(), self.restore_status)
        self.assertEqual(reply.headers["Cache-Control"], "no-store")
        call = next(item for item in self.guard_seen if item[1] == "/auth/restore-status")
        self.assertEqual(call[2]["Authorization"], f"Bearer {GUARD_KEY}")
        self.assertEqual(self.seen, [])
        # Another method or path still needs the session.
        self.assertEqual((await self.client.post("/luntu/api/restore-status")).status, 401)
        self.assertEqual((await self.client.get("/luntu/api/restore-status/x")).status, 401)

    async def test_the_restore_status_is_a_bad_gateway_when_the_guard_is_gone(self):
        await self.guard_server.close()
        self.guard_server = None
        reply = await self.client.get("/luntu/api/restore-status")
        self.assertEqual(reply.status, 502)
        self.assertIn("error", await reply.json())
        self.assertEqual(self.seen, [])

    async def test_health_needs_no_account(self):
        self.assertEqual((await self.client.get("/luntu/health")).status, 200)
        await self.backend.close()
        self.assertEqual((await self.client.get("/luntu/health")).status, 503)

    # Server-sent events arrive in pieces, not after the end of the stream.
    async def test_server_sent_events_stream(self):
        cookies = await self.sign_in()
        reply = await self.client.get("/luntu/api/events", cookies=cookies)
        self.assertEqual(reply.headers["Content-Type"], "text/event-stream")
        first = await reply.content.readline()
        self.assertEqual(first, b"data: 0\n")
        self.assertEqual((await reply.content.read()).count(b"data: "), 2)


if __name__ == "__main__":
    unittest.main()
