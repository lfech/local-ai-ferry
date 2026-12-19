# tests/test_luntu_gate.py - The sign-in gate of Luntu: signed account headers, stripped client headers, streaming.
"""The gate (docker/luntu/gate.py) in front of Luntu.

The signing and header rules run everywhere. The forwarding test needs aiohttp, which the gate's image has: it runs the
gate in-process against a stand-in backend that reports the headers it received, so it also runs in a checkout that
has aiohttp installed (or inside the loaf/luntu image).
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

from loaf import assets, config, training

KEY = b"0123456789abcdef" * 4
HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None


class SigningTests(unittest.TestCase):
    def setUp(self):
        self.gate = training.gate_module()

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

    # The browser cannot choose its account: every X-Loaf-Account* header of any spelling is replaced.
    def test_account_headers_from_the_browser_never_pass(self):
        browser = {"Host": "127.0.0.1:3002", "Accept": "*/*", "Cookie": "loaf_research_ui=abc",
                   "x-loaf-account": "root", "X-LOAF-ACCOUNT-SIGNATURE": "00", "X-Loaf-Account-Time": "1",
                   "X-Loaf-Account-Extra": "1", "X-Forwarded-For": "1.2.3.4", "Authorization": "Basic x"}
        forwarded = self.gate.forwarded_headers(browser, "alice", KEY)
        self.assertEqual({name for name in forwarded if name.lower().startswith("x-loaf-account")},
                         {"X-Loaf-Account", "X-Loaf-Account-Time", "X-Loaf-Account-Signature"})
        self.assertEqual(forwarded["X-Loaf-Account"], "alice")
        self.assertNotEqual(forwarded["X-Loaf-Account-Time"], "1")
        self.assertEqual(forwarded["X-Loaf-Account-Signature"], hmac.new(
            KEY, f"alice\n{forwarded['X-Loaf-Account-Time']}".encode(), hashlib.sha256).hexdigest())
        self.assertEqual({name for name in forwarded if not name.lower().startswith("x-loaf-account")},
                         {"Host", "Accept"})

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
        self.assertEqual(training.GATE_SCRIPT.parts[-3:], ("docker", "luntu", "gate.py"))

    # The gate needs the signing key to start: a missing or short key stops it before it forwards anything.
    @unittest.skipUnless(HAS_AIOHTTP, "aiohttp is not installed; the gate's image has it.")
    def test_a_missing_or_short_signing_key_stops_the_gate(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            accounts, key = Path(folder, "accounts"), Path(folder, "key")
            accounts.write_text(f"alice:{self.gate.hash_password('pw', n=2 ** 10)}\n")
            with mock.patch.object(self.gate, "ACCOUNTS_FILE", accounts), \
                    mock.patch.object(self.gate, "SIGNING_KEY_FILE", key), mock.patch("sys.stderr"):
                self.assertEqual(self.gate.main(), 1)
                key.write_text("short")
                self.assertEqual(self.gate.main(), 1)


class GateAccountTests(unittest.TestCase):
    """The gate runs as the accounts file's owner without capabilities; the files give it the access it needs (RUI-2, RUI-3, CFG-5)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf-gate-")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        (self.project / "config").mkdir()
        self.settings = config.load(self.project)
        self.accounts = training.accounts_file(self.project, self.settings)
        self.key = training.ui_keys(self.project, self.settings)[0]

    def test_compose_runs_the_gate_unprivileged_and_publishes_it_on_the_loopback_address(self):
        text = (assets.DATA_DIR / "compose.yml").read_text(encoding="utf-8")
        gate = text.split("  research-ui-gate:\n")[1].split("\n  research-worker:")[0]
        self.assertIn('user: "${LOAF_RESEARCH_UI_GATE_USER:-1000:1000}"', gate)
        self.assertIn("cap_drop: [ALL]", gate)
        self.assertNotIn("cap_add", gate)
        self.assertNotIn('"0:0"', gate)
        self.assertIn("host_ip: 127.0.0.1", gate)
        self.assertIn("LOAF_RESEARCH_UI_SESSIONS: /gate/sessions.json", gate)
        self.assertIn("- gate-sessions:/gate", gate)

    def test_sessions_are_kept_across_a_gate_restart_in_an_owner_only_file(self):
        gate = training.gate_module()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "sessions.json")
            now = [1000.0]
            clock = lambda: now[0]
            first = gate.Sessions(clock=clock, path=path)
            token = first.create("alice")
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            second = gate.Sessions(clock=clock, path=path)
            self.assertEqual(second.account(token), "alice")
            now[0] += gate.SESSION_SECONDS
            third = gate.Sessions(clock=clock, path=path)
            self.assertIsNone(third.account(token))
            second.end(token)
            self.assertIsNone(gate.Sessions(clock=clock, path=path).account(token))

    def test_the_user_is_the_owner_of_the_accounts_file(self):
        training.write_accounts(self.accounts, {"alice": "x"})
        training.ensure_ui_keys(self.project, self.settings)
        stats = self.accounts.stat()
        self.assertEqual(training.gate_user(self.project, self.settings), (f"{stats.st_uid}:{stats.st_gid}", str(self.key.stat().st_gid)))
        self.assertEqual(stat.S_IMODE(self.accounts.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.key.stat().st_mode), 0o600)

    def test_a_key_that_the_owner_cannot_read_is_refused(self):
        training.write_accounts(self.accounts, {"alice": "x"})
        training.ensure_ui_keys(self.project, self.settings)
        self.key.chmod(0o200)
        with self.assertRaisesRegex(training.TrainingError, "cannot read"):
            training.gate_user(self.project, self.settings)
        # Owner-only with another owner is unreadable for the gate too; the group or others may read.
        owner = mock.Mock(st_uid=5, st_gid=7, st_mode=stat.S_IFREG | 0o600)
        other = mock.Mock(st_uid=6, st_gid=8, st_mode=stat.S_IFREG | 0o600)
        paths = mock.patch.object(training, "accounts_file", return_value=self.accounts), \
            mock.patch.object(training, "ui_keys", return_value=(self.key, self.key))
        with paths[0], paths[1], mock.patch.object(Path, "stat", side_effect=[owner, other]), \
                self.assertRaises(training.TrainingError):
            training.gate_user(self.project, self.settings)
        other.st_mode = stat.S_IFREG | 0o640
        with paths[0], paths[1], mock.patch.object(Path, "stat", side_effect=[owner, other]):
            self.assertEqual(training.gate_user(self.project, self.settings), ("5:7", "8"))

    def test_the_system_deployment_shares_the_accounts_file_and_keys_with_its_group_only(self):
        (self.project / "config").chmod(0o2750)
        self.accounts.parent.mkdir()
        self.accounts.parent.chmod(0o2750)
        training.write_accounts(self.accounts, {"alice": "x"})
        training.write_accounts(training.passwords_file(self.accounts), {"alice": "pw"}, shared=False)
        training.ensure_ui_keys(self.project, self.settings)
        self.assertEqual(stat.S_IMODE(self.accounts.stat().st_mode), 0o640)
        self.assertEqual(stat.S_IMODE(self.key.stat().st_mode), 0o640)
        self.assertEqual(stat.S_IMODE(training.passwords_file(self.accounts).stat().st_mode), 0o600)

    def test_the_openlit_gate_forwards_only_its_own_cookies(self):
        source = (assets.DATA_DIR / "docker/insight-openlit-app/gate.js").read_text(encoding="utf-8")
        self.assertIn("function ownCookies(header)", source)
        self.assertIn("next-auth", source)
        self.assertNotIn("request.headers.cookie;", source)
        self.assertEqual(source.count("ownCookies(request.headers.cookie)"), 2)


# RUI-2, RUI-4
@unittest.skipUnless(HAS_AIOHTTP, "aiohttp is not installed; the gate's image has it.")
class ForwardingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from aiohttp import web
        from aiohttp.test_utils import TestClient, TestServer

        self.gate = training.gate_module()
        self.seen = []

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
        accounts = {"alice": self.gate.hash_password("right", n=2 ** 10)}
        self.client = TestClient(TestServer(self.gate.application(accounts, KEY)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.addAsyncCleanup(self.backend.close)

    async def sign_in(self):
        reply = await self.client.post("/loaf/login", data={"account": "alice", "password": "right"}, allow_redirects=False)
        self.assertEqual(reply.status, 303)
        return reply.cookies

    async def test_the_favicon_is_public_fixed_and_the_same_as_the_apps(self):
        from pathlib import Path

        reply = await self.client.get("/loaf/favicon.svg", allow_redirects=False)  # no session
        self.assertEqual((reply.status, reply.content_type), (200, "image/svg+xml"))
        self.assertIn("max-age", reply.headers["Cache-Control"])
        self.assertEqual(reply.headers["X-Content-Type-Options"], "nosniff")
        text = await reply.text()
        self.assertEqual(text, self.gate.FAVICON)
        self.assertTrue(text.startswith("<svg") and "<script" not in text and "href" not in text)
        self.assertEqual(self.seen, [])  # the gate answers itself; nothing reaches Luntu
        app_icon = Path(training.GATE_SCRIPT).parent / "web" / "static" / "favicon.svg"
        self.assertEqual(app_icon.read_text(), self.gate.FAVICON)
        self.assertIn('<link rel="icon" href="/loaf/favicon.svg"', await (await self.client.get("/loaf/login")).text())
        # Only that path is public: a POST or another file still needs the session.
        self.assertEqual((await self.client.post("/loaf/favicon.svg", allow_redirects=False)).status, 401)
        self.assertEqual((await self.client.get("/loaf/favicon.ico", allow_redirects=False)).status, 401)

    async def test_only_signed_in_requests_reach_luntu_and_carry_the_signed_account(self):
        reply = await self.client.get("/loaf/api/me")
        self.assertEqual(reply.status, 401)
        self.assertEqual(self.seen, [])
        bad = await self.client.post("/loaf/login", data={"account": "alice", "password": "wrong"})
        self.assertEqual(bad.status, 401)
        self.assertIn("Luntu sign-in", await bad.text())
        self.assertIn("The account or the password is wrong.", await bad.text())
        self.assertEqual(bad.headers["Content-Security-Policy"], self.gate.LOGIN_CSP)
        # "no-referrer" would make the browser send "Origin: null" with the form and the gate would refuse it.
        self.assertEqual(bad.headers["Referrer-Policy"], "same-origin")
        cookies = await self.sign_in()
        # The browser's own account headers are replaced by the signed ones of the session's account.
        reply = await self.client.get("/loaf/api/me", cookies=cookies, headers={
            "X-Loaf-Account": "root", "X-Loaf-Account-Signature": "forged", "X-Loaf-Account-Time": "1"})
        self.assertEqual(reply.status, 200)
        received = {name.lower(): value for name, value in (await reply.json())["headers"].items()}
        self.assertEqual(received["x-loaf-account"], "alice")
        self.assertEqual(received["x-loaf-account-signature"], hmac.new(
            KEY, f"alice\n{received['x-loaf-account-time']}".encode(), hashlib.sha256).hexdigest())
        self.assertNotIn("cookie", received)
        self.assertEqual(len(self.seen), 1)
        # Signing out ends the session.
        await self.client.get("/loaf/logout", cookies=cookies, allow_redirects=False)
        self.assertEqual((await self.client.get("/loaf/api/me", cookies=cookies)).status, 401)

    # Luntu answers 401 without the headers, which still shows that it is up.
    # A failed sign-in keeps its slot through the pause, so parallel guesses beyond the slots get 429 (RUI-4).
    async def test_a_failed_sign_in_holds_its_slot_through_the_delay(self):
        wrong = {"account": "alice", "password": "wrong"}
        with mock.patch.object(self.gate, "FAILURE_DELAY", 0.5):
            replies = await asyncio.gather(*(self.client.post("/loaf/login", data=wrong)
                                             for _ in range(self.gate.MAX_SIGN_INS)))
            self.assertEqual({reply.status for reply in replies}, {401})
            held = [asyncio.ensure_future(self.client.post("/loaf/login", data=wrong))
                    for _ in range(self.gate.MAX_SIGN_INS)]
            await asyncio.sleep(0.2)
            extra = await self.client.post("/loaf/login", data=wrong)
            self.assertEqual(extra.status, 429)
            self.assertEqual({reply.status for reply in await asyncio.gather(*held)}, {401})

    # The request handling's refusals: nothing reaches Luntu.
    async def test_refused_requests_never_reach_luntu(self):
        cookies = await self.sign_in()
        cross = await self.client.post("/loaf/api/job", cookies=cookies, headers={"Origin": "http://evil.example"})
        self.assertEqual(cross.status, 403)
        site = await self.client.get("/loaf/api/me", cookies=cookies, headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(site.status, 403)
        forged = await self.client.post("/loaf/login", data={"account": "alice", "password": "right"},
                                        headers={"Origin": "http://evil.example"})
        self.assertEqual(forged.status, 403)
        large = await self.client.post("/loaf/login", data={"account": "a", "password": "x" * 5000})
        self.assertEqual(large.status, 413)
        upgrade = await self.client.get("/loaf/ws", cookies=cookies, headers={"Upgrade": "websocket", "Connection": "Upgrade"})
        self.assertEqual(upgrade.status, 501)
        self.assertEqual(self.seen, [])

    async def test_an_unknown_account_and_a_wrong_password_look_alike(self):
        replies = [await self.client.post("/loaf/login", data={"account": name, "password": "wrong"})
                   for name in ("alice", "nobody")]
        self.assertEqual([reply.status for reply in replies], [401, 401])
        self.assertEqual(await replies[0].text(), await replies[1].text())
        self.assertNotIn("loaf_research_ui_", "".join(reply.headers.get("Set-Cookie", "") for reply in replies))

    async def test_a_browser_without_a_session_is_sent_to_the_sign_in_and_cookies_stay_behind(self):
        page = await self.client.get("/loaf/", headers={"Accept": "text/html"}, allow_redirects=False)
        self.assertEqual((page.status, page.headers["Location"]), (303, "/loaf/login"))
        self.assertEqual((await self.client.get("/loaf/login")).headers["X-Frame-Options"], "DENY")
        self.assertEqual((await self.client.get("/loaf/login")).headers["Content-Security-Policy"], self.gate.LOGIN_CSP)
        cookies = await self.sign_in()
        cookie = next(iter(cookies.values()))
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Strict")
        self.assertEqual(cookie["path"], "/loaf")
        # The path keeps the session cookie away from other local services; outside the prefix nothing reaches Luntu.
        redirect = await self.client.get("/", allow_redirects=False)
        self.assertEqual((redirect.status, redirect.headers["Location"]), (303, "/loaf/"))
        self.assertEqual((await self.client.get("/api/me", cookies=cookies)).status, 404)
        self.assertEqual(self.seen, [])

    # RUI-4: 12 h sessions, 4 sign-ins at a time, a 1 s pause after a failure, and every sign-in in the log.
    async def test_the_gate_s_limits_and_its_sign_in_log(self):
        self.assertEqual((self.gate.SESSION_SECONDS, self.gate.MAX_SIGN_INS, self.gate.FAILURE_DELAY), (12 * 3600, 4, 1.0))
        out = io.StringIO()
        with mock.patch.object(self.gate, "FAILURE_DELAY", 0), contextlib.redirect_stdout(out):
            await self.client.post("/loaf/login", data={"account": "alice", "password": "wrong"})
            await self.sign_in()
        self.assertIn("failed sign-in for 'alice'", out.getvalue())
        self.assertIn("alice signed in", out.getvalue())

    async def test_an_unreachable_luntu_answers_502(self):
        cookies = await self.sign_in()
        await self.backend.close()
        self.assertEqual((await self.client.get("/loaf/api/me", cookies=cookies)).status, 502)

    async def test_health_needs_no_account(self):
        self.assertEqual((await self.client.get("/loaf/health")).status, 200)
        await self.backend.close()
        self.assertEqual((await self.client.get("/loaf/health")).status, 503)

    # Server-sent events arrive in pieces, not after the end of the stream.
    async def test_server_sent_events_stream(self):
        cookies = await self.sign_in()
        reply = await self.client.get("/loaf/api/events", cookies=cookies)
        self.assertEqual(reply.headers["Content-Type"], "text/event-stream")
        first = await reply.content.readline()
        self.assertEqual(first, b"data: 0\n")
        self.assertEqual((await reply.content.read()).count(b"data: "), 2)


if __name__ == "__main__":
    unittest.main()
