"""Verify native WebUI accounts and OpenLIT administrator access in disposable deployments."""

from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import secrets
import socket
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from loaf import cli, config, insight
from loaf.testing import Precondition
from tests import DATA
from tests.docker_support import DOCKER_COMPOSE, DOCKER_TESTS, command, compose_command, local_image_precondition
from tests.webui_chat import WebUIChat


WEBUI_TAG = os.environ.get("LOAF_TEST_WEBUI_TAG", "latest")
OPENLIT_TAG = os.environ.get("LOAF_TEST_OPENLIT_TAG", "latest")
OPENLIT = insight.COMPONENT["openlit"]


WEBUI_IMAGE = local_image_precondition(f"loaf/open-webui:{WEBUI_TAG}")
OPENLIT_IMAGES = tuple(local_image_precondition(f"{image}:{OPENLIT_TAG}") for image in OPENLIT.images)


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def disposable_project(case, settings, images, tag, profile):
    folder = tempfile.TemporaryDirectory(prefix="loaf-native-accounts-")
    case.addCleanup(folder.cleanup)
    namespace = f"na{uuid4().hex[:8]}"
    compose = cli.Compose(Path(folder.name), namespace=namespace, project_name=f"loaf-{namespace}", settings=settings)
    for image in images:
        fixture = f"{image}:{namespace}"
        command(["docker", "image", "tag", f"{image}:{tag}", fixture])
        case.addCleanup(command, ["docker", "image", "rm", fixture])
    case.addCleanup(compose_command, compose, cli.Step((profile,), ("down", "--volumes")), timeout=90)
    return compose


@unittest.skipUnless(DOCKER_TESTS, "Set RUN_DOCKER_TESTS=1 for native Open WebUI account integration.")
class WebUINativeAccountsTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE, WEBUI_IMAGE)

    def test_admin_creates_private_accounts_and_accounts_survive_recreation(self):
        port = free_port()
        compose = disposable_project(self, config.Settings(port=port), ("loaf/open-webui",), WEBUI_TAG, "offline")
        up = cli.Step(("offline",), ("up", "-d", "--wait", "--no-deps", "open-webui"))
        compose_command(compose, up, timeout=180)
        address = f"http://127.0.0.1:{port}"
        admin = WebUIChat(address)
        admin.require_sign_in()
        onboarding = admin.request("/api/config")
        self.assertTrue(onboarding["onboarding"])
        self.assertFalse(onboarding["features"]["enable_signup"])
        admin_credentials = self.credentials("admin")
        admin.sign_up(admin_credentials)
        self.require_signup_disabled(address)

        people = {}
        for name in ("first", "second"):
            credentials = self.credentials(name)
            created = admin.request("/api/v1/auths/add", {"name": name, "role": "user", **credentials})
            self.assertEqual(created["role"], "user")
            account = WebUIChat(address)
            account_id = account.sign_in(credentials)
            self.assertEqual(account_id, created["id"])
            messages = [{"role": "user", "content": f"Private note for {name}."}]
            chat_id = account.save("fixture", messages)
            people[name] = credentials, account_id, chat_id, messages
        self.assertNotEqual(people["first"][1], people["second"][1])

        # Reproduce the settings left by the former shared login on this disposable WebUI volume.
        emulate_previous_settings = (
            "from pathlib import Path\n"
            "import sqlite3\n"
            "data = Path('/app/backend/data')\n"
            "with sqlite3.connect(data / 'webui.db') as db:\n"
            "    db.execute('INSERT INTO config (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value', ('ui.enable_login_form', 'false'))\n"
            "(data / '.loaf-login').touch()\n"
        )
        compose_command(compose, cli.Step(up.profiles,
                        ("exec", "-T", "open-webui", "python3", "-c", emulate_previous_settings)))
        self.assertFalse(WebUIChat(address).request("/api/config")["features"]["enable_login_form"])
        recreate = cli.Step(up.profiles, (*up.arguments[:-1], "--force-recreate", "open-webui"))
        compose_command(compose, recreate, timeout=180)
        self.require_signup_disabled(address)
        admin.sign_in(admin_credentials)
        for person, other in (("first", "second"), ("second", "first")):
            credentials, account_id, chat_id, messages = people[person]
            account = WebUIChat(address)
            self.assertEqual(account.sign_in(credentials), account_id)
            self.assertEqual(account.saved_messages(chat_id, "fixture"), messages)
            with self.assertRaises(HTTPError) as private:
                account.saved_messages(people[other][2], "fixture")
            self.assertIn(private.exception.code, (401, 403, 404))
            with self.assertRaises(HTTPError) as admin_denied:
                admin.saved_messages(chat_id, "fixture")
            self.assertIn(admin_denied.exception.code, (401, 403, 404))
        with self.assertRaises(HTTPError) as export:
            admin.request("/api/v1/chats/all/db")
        self.assertIn(export.exception.code, (401, 403, 404))

    def require_signup_disabled(self, address):
        visitor = WebUIChat(address)
        settings = visitor.request("/api/config")
        self.assertFalse(settings.get("onboarding", False))
        self.assertFalse(settings["features"]["enable_signup"])
        self.assertTrue(settings["features"]["enable_login_form"])
        with self.assertRaises(HTTPError) as closed:
            visitor.sign_up(self.credentials("uninvited"))
        self.assertEqual(closed.exception.code, 403)

    @staticmethod
    def credentials(name):
        return {"email": f"{name}@example.test", "password": "Pw-" + secrets.token_hex(12)}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@unittest.skipUnless(DOCKER_TESTS, "Set RUN_DOCKER_TESTS=1 for native OpenLIT authentication integration.")
class OpenLITNativeAdministratorTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE, *OPENLIT_IMAGES)

    def test_native_admin_session_admits_only_authenticated_dashboard_requests(self):
        port = free_port()
        settings = config.Settings(insight_openlit_enabled="true", insight_openlit_port=port)
        compose = disposable_project(self, settings, OPENLIT.images, OPENLIT_TAG, "insight")
        secret_file = insight.secret_file(settings, compose.project_dir, "openlit")
        secret_file.parent.mkdir(parents=True, exist_ok=True)
        secret_file.touch(mode=0o600)
        secret_file.write_text(insight.new_secrets("openlit"))
        credentials = insight.parse_secrets(secret_file.read_bytes(), "openlit", secret_file)
        step = cli.Step(("insight",), ("up", "-d", "--wait", *OPENLIT.services))
        compose_command(compose, step, timeout=240)

        address = f"http://localhost:{port}"
        browser = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()), NoRedirect())
        with self.assertRaises(HTTPError) as sign_in:
            browser.open(address + "/", timeout=20)
        self.assertEqual(sign_in.exception.code, 302)
        self.assertEqual(sign_in.exception.headers["Location"], "/login")
        for path, status in (("/api/user/profile", 401), ("/api/telemetry/summary/trace", 401),
                             ("/register", 404)):
            with self.subTest(path=path), self.assertRaises(HTTPError) as denied:
                browser.open(address + path, timeout=20)
            self.assertEqual(denied.exception.code, status)
        with browser.open(address + "/login", timeout=20) as page:
            self.assertEqual(page.status, 200)
        with browser.open(address + "/api/auth/csrf", timeout=20) as csrf:
            csrf_token = json.load(csrf)["csrfToken"]
        form = {
            "csrfToken": csrf_token, "email": "user@openlit.io",
            "password": credentials["LOAF_OPENLIT_ADMIN_PASSWORD"], "json": "true",
        }
        request = Request(address + "/api/auth/callback/login", data=urlencode(form).encode("ascii"),
                          headers={"Content-Type": "application/x-www-form-urlencoded", "Origin": address})
        with browser.open(request, timeout=20) as signed_in:
            self.assertEqual(signed_in.status, 200)
        with browser.open(address + "/api/auth/session", timeout=20) as session:
            self.assertIs(json.load(session)["user"]["isInstanceAdmin"], True)
        with browser.open(address + "/api/user/profile", timeout=20) as profile:
            self.assertEqual(profile.status, 200)
