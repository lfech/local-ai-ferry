"""Verify native WebUI accounts and OpenLIT administrator access in disposable deployments."""

from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import secrets
import socket
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from loaf import cli, config, insight, luntu, transfer
from loaf.testing import Precondition
from loaf.testgroups import optional
from tests import DATA
from tests.docker_support import (
    DOCKER_COMPOSE, TEST_TAG, command, compose_command, local_image_precondition,
)
from tests.webui_chat import WebUIChat


WEBUI_TAG = os.environ.get("LOAF_TEST_WEBUI_TAG", TEST_TAG)
OPENLIT_TAG = os.environ.get("LOAF_TEST_OPENLIT_TAG", TEST_TAG)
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
    case.addCleanup(compose_command, compose, cli.Step((profile,), ("down", "--volumes", "--timeout", "2")), timeout=90)
    return compose


# Write files into the Luntu volume, their values on standard input. The OpenLIT image has a shell; the ClickHouse base
# image has none since 26.12.
def write_luntu_files(compose, files):
    command(["docker", "run", "--rm", "--interactive", "--pull", "never", "--network", "none",
             "--volume", f"{compose.project_name}-luntu:/luntu", "--entrypoint", "sh", f"loaf/insight-openlit:{OPENLIT_TAG}", "-c",
             'mkdir -p /luntu/secrets/openlit /luntu/secrets/clickhouse; '
             'while read -r name value; do printf %s "$value" > "/luntu/secrets/$name"; done'],
            input="".join(f"{name} {value}\n" for name, value in files.items()))


# The secret files of OpenLIT and ClickHouse, which Luntu's start writes in a real deployment. Returns the first password.
def write_openlit_secrets(compose):
    transfer.ensure_compose_volume(compose.project_dir, compose.project_name, "luntu")
    values = {secret.id: secret.new() for secret in luntu.SECRETS}
    write_luntu_files(compose, {f"{service}/{name}": values[secret] for service in ("openlit", "clickhouse")
                                for name, secret in luntu.SECRET_FILES[service].items()})
    return values["openlit-password"]


# WUI-1, WUI-5, WUI-6
@optional("docker")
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


@optional("docker")
class OpenLITNativeAdministratorTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE, *OPENLIT_IMAGES)

    def test_native_admin_session_admits_only_authenticated_dashboard_requests(self):
        port = free_port()
        settings = config.Settings(insight_openlit_enabled="true", insight_openlit_port=port)
        compose = disposable_project(self, settings, OPENLIT.images, OPENLIT_TAG, "insight")
        password = write_openlit_secrets(compose)
        compose.deployment = luntu.Deployment(compose.project_dir, compose.project_dir / "config", compose.namespace)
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
        self.sign_in(browser, address, password)
        with browser.open(address + "/api/user/profile", timeout=20) as profile:
            self.assertEqual(profile.status, 200)
        self.assertTrue(self.database_answers(browser, address))

        # No request reaches Next.js's image optimizer, which has critical faults, also not the administrator's.
        with build_opener(ProxyHandler({})).open(address + "/_next/image?url=%2Fimages%2Flogo.png&w=64&q=75", timeout=20) as logo:
            self.assertEqual((logo.status, logo.headers["Content-Type"]), (200, "image/png"))
        for path in ("/_next/image?url=https%3A%2F%2Fraw.githubusercontent.com%2Fa.png&w=64&q=75", "/_next/image/",
                     "/_next/%69mage?url=%2Fopenapi.yaml&w=64&q=75", "/_next/image?url=%2Fimages%2F..%2Fopenapi.yaml&w=64&q=75",
                     "/_next/image?url=%2Fimages%2Flogo.png%3Fa&w=64&q=75"):
            with self.subTest(path=path), self.assertRaises(HTTPError) as denied:
                browser.open(address + path, timeout=20)
            self.assertEqual(denied.exception.code, 404)

        # The receiver that loaf builds into the image writes the traces of the collector to ClickHouse.
        self.in_openlit(compose, """node -e '
            const id = "0af7651916cd43dd8448eb211c80319c", now = Date.now() + "000000";
            const body = {resourceSpans: [{resource: {attributes: [{key: "service.name", value: {stringValue: "loaf-test"}}]},
                scopeSpans: [{spans: [{traceId: id, spanId: "b7ad6b7169203331", name: "loaf-test-span", kind: 1,
                    startTimeUnixNano: now, endTimeUnixNano: now}]}]}]};
            fetch("http://127.0.0.1:4318/v1/traces", {method: "POST", headers: {"content-type": "application/json"},
                body: JSON.stringify(body)}).then(async r => { if (!r.ok) throw new Error(r.status + await r.text()); });
        '""")
        # The ClickHouse image has no shell, so clickhouse local reads the password file.
        clickhouse = ["docker", "exec", f"{compose.project_name}-insight-openlit-clickhouse-1", "clickhouse"]
        key = command([*clickhouse, "local", "--query", "SELECT file('/run/secrets/openlit-clickhouse')"]).strip()
        count = [*clickhouse, "client", "--user=default", f"--password={key}",
                 "--query=SELECT count() FROM openlit.otel_traces WHERE SpanName = 'loaf-test-span'"]
        for _ in range(30):
            found = command(count)
            if found.strip() == "1":
                break
            time.sleep(1)
        self.assertEqual(found.strip(), "1")

        # A password changed inside OpenLIT stays, also with the marker of an earlier release; a renewal in loaf replaces it.
        own = "Own-" + secrets.token_hex(12)
        change = Request(address + "/api/user/profile", headers={"Content-Type": "application/json", "Origin": address},
                         data=json.dumps({"currentPassword": password, "newPassword": own}).encode())
        with browser.open(change, timeout=20) as changed:
            self.assertEqual(changed.status, 200)
        renewed = luntu.SECRET["openlit-password"].new()
        marker = "/app/client/data/.loaf-admin-bootstrap"
        for case, valid, refused in (("own password", own, password), ("marker without a hash", own, password),
                                     ("renewed", renewed, own), ("renewed, next start", renewed, own)):
            with self.subTest(case):
                if case == "marker without a hash":
                    self.in_openlit(compose, f"head -n 1 {marker} > {marker}.old && mv {marker}.old {marker}")
                elif case == "renewed":
                    # OpenLIT keeps the ClickHouse password of its first start in its own database.
                    write_luntu_files(compose, {"openlit/openlit-password": renewed,
                                                **dict.fromkeys(("openlit/openlit-clickhouse", "clickhouse/openlit-clickhouse"),
                                                                luntu.SECRET["openlit-clickhouse"].new())})
                chosen = OPENLIT.services if case == "renewed" else ("--no-deps", "insight-openlit")
                compose_command(compose, cli.Step(step.profiles, (*step.arguments[:3], "--force-recreate", *chosen)), timeout=240)
                browser = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()), NoRedirect())
                self.sign_in(browser, address, valid)
                self.assertTrue(self.database_answers(browser, address))
                self.assertEqual([self.signs_in(address, entry) for entry in (valid, refused)], [True, False])
                lines = self.in_openlit(compose, f"cat {marker}").splitlines()
                self.assertEqual(len(lines), 2)
                self.assertRegex(lines[1], r"^\$2b\$10\$")

    @staticmethod
    def database_answers(browser, address):
        """Whether OpenLIT reaches its ClickHouse database, tables included, with the connection that it has stored."""
        def ask(path, body):
            request = Request(address + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json",
                                                                                       "Origin": address})
            with browser.open(request, timeout=30) as reply:
                return json.load(reply)

        period = {"start": "2026-01-01T00:00:00Z", "end": "2026-12-31T00:00:00Z", "type": "24H"}
        return (ask("/api/clickhouse", {}).get("data") is True
                and not ask("/api/metrics/request/total", {"operationType": "llm", "timeLimit": period}).get("err"))

    @staticmethod
    def in_openlit(compose, script):
        return command(["docker", "exec", f"{compose.project_name}-insight-openlit-1", "sh", "-c", script])

    def signs_in(self, address, password):
        try:
            self.sign_in(build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()), NoRedirect()), address, password)
        except HTTPError as exc:
            self.assertEqual(exc.code, 401)
            return False
        return True

    def sign_in(self, browser, address, password):
        with browser.open(address + "/api/auth/csrf", timeout=20) as csrf:
            csrf_token = json.load(csrf)["csrfToken"]
        form = {
            "csrfToken": csrf_token, "email": "user@openlit.io",
            "password": password, "json": "true",
        }
        request = Request(address + "/api/auth/callback/login", data=urlencode(form).encode("ascii"),
                          headers={"Content-Type": "application/x-www-form-urlencoded", "Origin": address})
        with browser.open(request, timeout=20) as signed_in:
            self.assertEqual(signed_in.status, 200)
        with browser.open(address + "/api/auth/session", timeout=20) as session:
            self.assertIs(json.load(session)["user"]["isInstanceAdmin"], True)
