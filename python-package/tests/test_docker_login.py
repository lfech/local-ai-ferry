# tests/test_docker_login.py - The identity boundary against a live login service.
"""Start only the login service of a disposable project from loaf's own runtime files and check, with real Rauthy
tokens, the bootstrap roles and the research account API's authorization: current grants, disabled accounts,
changed tokens, other clients' tokens, another issuer and an unreachable login service. With Ferry's WebUI image,
sign accounts in through the normal OAuth endpoints and check their grants, private chats and in-session removal.

Test-only changes after loaf writes the runtime files: a bootstrap API key administers users and roles, and the
password grant on the research and OpenLIT clients issues tokens without a browser.
"""
import base64
from http.cookiejar import CookieJar
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import random
import secrets
import socket
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from loaf import cli, config, insight, login
from loaf import vllm as vllm_backend
from loaf.testing import Precondition
from tests import DATA
from tests.docker_support import DOCKER_COMPOSE, DOCKER_TESTS, command, local_image_precondition

OPENLIT_IMAGES = insight.COMPONENT["openlit"].images
LOGIN_IMAGE = local_image_precondition("loaf/login")
# The tag of a WebUI image built from this checkout, such as `docker build -t loaf/open-webui:TAG` of its directory.
WEBUI_TAG = os.environ.get("LOAF_TEST_WEBUI_TAG", "latest")
# The vLLM image, and the deployment whose vllm volume has the model; latest is the default deployment.
VLLM_TAG = os.environ.get("LOAF_TEST_VLLM_TAG", "latest")
VLLM_VOLUME = "loaf-vllm" if VLLM_TAG == "latest" else f"loaf-{VLLM_TAG}-vllm"
VLLM_MODELS = cli.read_model_file(Path(__file__).parent / "fixtures/defaults/models.ini")[1]
PASSWORD = "Pw-" + secrets.token_hex(12)


# The tag of an OpenLIT image built from this checkout.
OPENLIT_TAG = os.environ.get("LOAF_TEST_OPENLIT_TAG", "latest")


def check_openlit_gate():
    """The OpenLIT image must carry the checkout's gate."""
    for name in ("gate.js", "start.sh"):
        baked = command(["docker", "run", "--rm", "--pull", "never", "--network", "none", "--entrypoint", "cat",
                         f"loaf/insight-openlit:{OPENLIT_TAG}", f"/opt/loaf/{name}"])
        if baked != (DATA / "docker/insight-openlit-app" / name).read_text():
            raise AssertionError(f"loaf/insight-openlit:{OPENLIT_TAG} predates the checkout's gate; rebuild it, or set "
                                 "LOAF_TEST_OPENLIT_TAG to a current build.")


OPENLIT_IMAGE = Precondition(f"Ferry's gate in loaf/insight-openlit:{OPENLIT_TAG}", check_openlit_gate,
                             (local_image_precondition(f"loaf/insight-openlit:{OPENLIT_TAG}"),
                              local_image_precondition(f"loaf/insight-openlit-clickhouse:{OPENLIT_TAG}")))


def check_webui_policy():
    """The WebUI image must carry the checkout's Ferry login policy, or the case would test an older build."""
    baked = command(["docker", "run", "--rm", "--pull", "never", "--network", "none", "--entrypoint", "cat",
                     f"loaf/open-webui:{WEBUI_TAG}", "/app/backend/open_webui/utils/ferry_login.py"])
    if baked != (DATA / "docker/open-webui/ferry_login.py").read_text():
        raise AssertionError(f"loaf/open-webui:{WEBUI_TAG} predates the checkout's login policy; rebuild it, or "
                             "set LOAF_TEST_WEBUI_TAG to a current build.")


WEBUI_IMAGE = Precondition(f"Ferry's login policy in loaf/open-webui:{WEBUI_TAG}", check_webui_policy,
                           (local_image_precondition(f"loaf/open-webui:{WEBUI_TAG}"),))

spec = importlib.util.spec_from_file_location("research_account", DATA / "docker/research/account.py")
account = importlib.util.module_from_spec(spec)
spec.loader.exec_module(account)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *arguments, **options):
        return None


class LoginService:
    """One disposable project whose login service, and optionally the offline WebUI, runs in namespace NAME. With
    vllm, the WebUI also gets [vllm] behind its signed router, serving a copy of VLLM_VOLUME's
    model. With openlit, OpenLIT and its database also run; login=False leaves the login service out."""

    def __init__(self, root: Path, *, webui=False, vllm=False, openlit=False, login=True):
        self.namespace = f"lg{uuid4().hex[:8]}"
        self.project, self.port, self.webui_port = root / self.namespace, free_port(), free_port()
        self.webui, self.vllm, self.openlit, self.login = webui or vllm, vllm, openlit, login
        self.openlit_port = free_port()
        self.base = f"http://127.0.0.1:{self.port}/auth/v1"
        self.issuer = f"http://login.localhost:{self.port}/auth/v1"
        self.api_key = "API-Key fixture$" + secrets.token_hex(32)
        (self.project / "config").mkdir(parents=True)
        # The default login subnet may belong to another deployment on this host; 198.18.0.0/15 is for such uses.
        (self.project / "config/config.ini").write_text(
            f"[launcher]\nnamespace = {self.namespace}\n[login]\nenabled = {str(login).lower()}\nport = {self.port}\n"
            f"subnet = 198.18.{random.randrange(1, 256)}.0/24\n[webui]\nport = {self.webui_port}\n"
            "[terminal_server]\nenabled = false\n[mcpo]\nenabled = false\n[web_search]\nenabled = false\n"
            + ("[vllm]\nenabled = true\ngpu_memory_utilization = 0.2\nmax_model_len = 4096\n" if vllm else "")
            + "[insight.telemetry]\nenabled = false\n[insight.openlit]\n"
              f"enabled = {str(openlit).lower()}\nport = {self.openlit_port}\n")
        self.settings = config.load(self.project / "config", namespace_name=self.namespace)
        if vllm:
            self.settings = vllm_backend.with_model(self.settings, VLLM_MODELS, "models.ini")
        self.http = build_opener(ProxyHandler({}))
        command(["docker", "image", "tag", "loaf/login:latest", f"loaf/login:{self.namespace}"])
        if self.webui:
            command(["docker", "image", "tag", f"loaf/open-webui:{WEBUI_TAG}", f"loaf/open-webui:{self.namespace}"])
        if openlit:
            for image in OPENLIT_IMAGES:
                command(["docker", "image", "tag", f"{image}:{OPENLIT_TAG}", f"{image}:{self.namespace}"])
        if vllm:
            command(["docker", "image", "tag", f"loaf/vllm:{VLLM_TAG}", f"loaf/vllm:{self.namespace}"])

    def compose(self, *arguments):
        compose = cli.Compose(self.project, namespace=self.namespace, project_name=f"loaf-{self.namespace}",
                              settings=self.settings)
        step = cli.Step(("login", *(("offline",) if self.webui else ()), *(("vllm",) if self.vllm else ()),
                         *(("insight",) if self.openlit else ())),
                        arguments)
        env = dict(os.environ, **compose.prepare_step(step))
        if arguments[0] == "up" and self.login:
            self.allow_fixture_access()
        return command(compose.command(step), env=env, timeout=900 if self.vllm else 300, cwd=self.project)

    # Test-only: an API key for users and roles, and the password grant for the research and OpenLIT clients.
    def allow_fixture_access(self):
        directory = login.runtime_dir(self.project, self.namespace)
        name, secret = self.api_key.removeprefix("API-Key ").split("$")
        key = {"name": name, "access": [{"group": group, "access_rights": ["read", "create", "update", "delete"]}
                                        for group in ("Users", "Roles", "Groups")]}
        environment = directory / "rauthy.env"
        text = environment.read_text()
        if "BOOTSTRAP_API_KEY" not in text:
            environment.write_text(text + f"BOOTSTRAP_API_KEY={base64.b64encode(json.dumps(key).encode()).decode()}\n"
                                   f"BOOTSTRAP_API_KEY_SECRET={secret}\n")
        clients_file = directory / "service/bootstrap/clients.json"
        clients = json.loads(clients_file.read_text())
        for client in clients:
            if client["id"] in ("loaf-research", "openlit"):
                client["enabled"] = True
                client["flows_enabled"] = sorted({*client["flows_enabled"], "password"})
        clients_file.write_text(json.dumps(clients, indent=2) + "\n")

    def start(self):
        login.ensure_secrets(login.secret_file(self.settings, self.project), self.settings.login_tls_host)
        if self.openlit:
            insight.secret_file(self.settings, self.project, "openlit").write_text(insight.new_secrets("openlit"))
        if self.vllm:
            # The model that loaf download vllm fetched for that deployment, so the case needs no network.
            command(["docker", "run", "--rm", "--network", "none", "--entrypoint", "cp", "-v", f"{VLLM_VOLUME}:/from:ro",
                     "-v", f"loaf-{self.namespace}-vllm:/vllm", f"loaf/vllm:{VLLM_TAG}", "-a", "/from/models", "/vllm/"],
                    timeout=300)
        # The WebUI alone: its chats and grants need neither Ollama nor the model router.
        self.compose("up", "-d", "--wait", "--no-deps", *(("login",) if self.login else ()), *(("open-webui",) if self.webui else ()),
                     *(("vllm", "inference-vllm") if self.vllm else ()),
                     *(insight.COMPONENT["openlit"].services if self.openlit else ()))

    def remove(self):
        self.compose("down", "--volumes")
        command(["docker", "image", "rm", f"loaf/login:{self.namespace}",
                 *((f"loaf/open-webui:{self.namespace}",) if self.webui else ()),
                 *((f"loaf/vllm:{self.namespace}",) if self.vllm else ()),
                 *((f"{image}:{self.namespace}" for image in OPENLIT_IMAGES) if self.openlit else ())])

    def call(self, method, path, body=None, *, form=None, token=None):
        # Token requests carry their client in the form; the API key administers users and roles.
        headers = {"Content-Type": "application/x-www-form-urlencoded" if form else "application/json"}
        if not form:
            headers["Authorization"] = f"Bearer {token}" if token else self.api_key
        data = urlencode(form).encode() if form else None if body is None else json.dumps(body).encode()
        try:
            with self.http.open(Request(self.base + path, data=data, headers=headers, method=method), timeout=10) as reply:
                return reply.status, json.loads(reply.read() or b"null")
        except HTTPError as error:
            with error:
                return error.code, error.read().decode(errors="replace")

    def account(self, email, roles, groups=None):
        status, user = self.call("POST", "/users", {"email": email, "given_name": "Test", "language": "en",
                                                    "roles": roles, **({"groups": groups} if groups else {})})
        assert status == 200, (status, user)
        self.update(user["id"], email, roles, password=PASSWORD, groups=groups)
        return user["id"]

    def update(self, user_id, email, roles, *, enabled=True, password=None, groups=None):
        body = {"email": email, "given_name": "Test", "language": "en", "roles": roles, "enabled": enabled,
                "email_verified": True, **({"password": password} if password else {}),
                **({"groups": groups} if groups is not None else {})}
        status, answer = self.call("PUT", f"/users/{user_id}", body)
        assert status == 200, (status, answer)

    def token(self, email, client="loaf-research"):
        form = {"grant_type": "password", "client_id": client, "username": email, "password": PASSWORD,
                "scope": "openid"}
        if client == "openlit":
            form["client_secret"] = login.read_secrets(login.secret_file(self.settings, self.project))["OPENLIT_SECRET"]
        status, answer = self.call("POST", "/oidc/token", form=form)
        assert status == 200, (status, answer)
        return answer["access_token"]

    # Sign in to an application the way a browser does: its login, Rauthy's page, proof of work and password, callback.
    def browser_sign_in(self, email, start):
        """The callback's status, the browser's cookies, and the function that makes the browser's requests."""
        jar = CookieJar()
        browser = build_opener(ProxyHandler({}), HTTPCookieProcessor(jar), NoRedirect())

        def visit(url, body=None, headers=None):
            request = Request(url, data=None if body is None else json.dumps(body).encode(), headers=headers or {},
                              method="GET" if body is None else "POST")
            try:
                with browser.open(request, timeout=30) as reply:
                    return reply.status, reply.headers, reply.read().decode()
            except HTTPError as error:
                with error:
                    return error.code, error.headers, error.read().decode()

        status, headers, _ = visit(start)
        assert status in (302, 307), status
        authorize = headers["Location"].replace(self.issuer, self.base)
        _, _, page = visit(authorize)
        csrf = page.split('id="tpl_csrf_token">', 1)[1].split("<", 1)[0]
        query = dict(parse_qsl(urlsplit(authorize).query))
        challenge = visit(f"{self.base}/pow", {})[2].strip().strip('"')
        body = {"email": email, "password": PASSWORD, "client_id": query["client_id"],
                "redirect_uri": query["redirect_uri"], "scopes": query["scope"].split(), "state": query["state"],
                **({"nonce": query["nonce"]} if "nonce" in query else {}), "code_challenge": query["code_challenge"],
                "code_challenge_method": query["code_challenge_method"], "pow": solve(challenge)}
        # Rauthy attaches its session to a non-GET request only with the page's token in x-csrf-token.
        status, headers, text = visit(f"{self.base}/oidc/authorize", body,
                                      {"Content-Type": "application/json", "x-csrf-token": csrf})
        assert status == 202, (status, text)
        status, headers, text = visit(headers["Location"])
        return status, jar, visit

    def webui_session(self, email):
        """The WebUI session token of a completed sign-in, or the HTTP status that refused it."""
        status, jar, _ = self.browser_sign_in(email, f"http://localhost:{self.webui_port}/oauth/oidc/login")
        token = next((cookie.value for cookie in jar if cookie.name == "token"), None)
        return token if status in (302, 303, 307) and token else status

    def webui_call(self, token, method, path, body=None):
        request = Request(f"http://localhost:{self.webui_port}{path}", method=method,
                          data=None if body is None else json.dumps(body).encode(),
                          headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with self.http.open(request, timeout=30) as reply:
                return reply.status, json.loads(reply.read() or b"null")
        except HTTPError as error:
            with error:
                return error.code, error.read().decode(errors="replace")


# Rauthy's proof of work (spow 0.7): append the first decimal counter whose SHA-256 has DIFFICULTY leading zero bits.
def solve(challenge: str) -> str:
    difficulty, prefix, counter = int(challenge[2:4]), hashlib.sha256(challenge.encode()), 0
    full, rest = divmod(difficulty, 8)
    while True:
        digest = prefix.copy()
        digest.update(str(counter).encode())
        value = digest.digest()
        if not any(value[:full]) and (rest == 0 or value[full] >> (8 - rest) == 0):
            return challenge + str(counter)
        counter += 1


class HostAccountAuth(account.AccountAuth):
    """The controller's check, sending its issuer requests to the published port of this host."""

    def __init__(self, issuer, base):
        super().__init__(issuer, "unused")
        opener = self.http
        self.http = type("Opener", (), {"open": lambda _, request, timeout=None: opener.open(
            Request(request.full_url.replace(issuer, base), headers=dict(request.header_items())), timeout=timeout)})()

    def status(self, token):
        try:
            return self.owner(f"Bearer {token}")
        except account.Rejected as rejected:
            return int(rejected.status)


@unittest.skipUnless(DOCKER_TESTS, "Set RUN_DOCKER_TESTS=1 to enable Docker tests.")
class LoginBoundaryTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE, LOGIN_IMAGE)

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="loaf-login-")
        cls.addClassCleanup(folder.cleanup)
        cls.service = LoginService(Path(folder.name))
        cls.addClassCleanup(cls.service.remove)
        cls.service.start()
        cls.auth = HostAccountAuth(cls.service.issuer + "/", cls.service.base + "/")

    # Rauthy seeds user and admin itself; the bootstrap must not add a second role of either name.
    def test_each_ferry_role_exists_once(self):
        status, roles = self.service.call("GET", "/roles")
        self.assertEqual(status, 200)
        self.assertEqual(sorted(role["name"] for role in roles), ["admin", "rauthy_admin", "researcher", "user"])

    # The consent groups exist once, and an account carries the one that Rauthy's administrator assigned.
    def test_consent_groups_exist_once_and_follow_the_administrator(self):
        service = self.service
        status, groups = service.call("GET", "/groups")
        self.assertEqual(status, 200)
        self.assertEqual(sorted(group["name"] for group in groups if group["name"].startswith("consent-")),
                         sorted(login.BOOTSTRAP_GROUPS))
        user = service.account("consent@example.test", ["user"])
        for assigned in ([login.CONSENT_GIVEN], ["consent-denied"], []):
            service.update(user, "consent@example.test", ["user"], groups=assigned)
            with self.subTest(groups=assigned):
                self.assertEqual(service.call("GET", f"/users/{user}")[1].get("groups") or [], assigned)

    # Only a current researcher grant passes, as one opaque account per subject; removal applies to issued tokens.
    def test_research_access_follows_current_grants(self):
        service, auth = self.service, self.auth
        first = service.account("first@example.test", ["user", "researcher"])
        service.account("second@example.test", ["researcher"])
        for email, roles in (("chat@example.test", ["user"]), ("admin@example.test", ["user", "admin"]),
                             ("idp@example.test", ["rauthy_admin"]), ("none@example.test", [])):
            service.account(email, roles)
            with self.subTest(roles=roles):
                self.assertEqual(auth.status(service.token(email)), 403)

        token, other = service.token("first@example.test"), service.token("second@example.test")
        owner = auth.status(token)
        self.assertRegex(owner, "^[0-9a-f]{64}$")
        self.assertNotEqual(owner, auth.status(other))

        service.update(first, "first@example.test", ["user"])
        self.assertEqual(auth.status(token), 403)
        service.update(first, "first@example.test", ["user", "researcher"])
        self.assertEqual(auth.status(token), owner)
        service.update(first, "first@example.test", ["user", "researcher"], enabled=False)
        self.assertEqual(auth.status(token), 401)
        service.update(first, "first@example.test", ["user", "researcher"])

        header, payload, signature = token.split(".")
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        claims["sub"] = json.loads(base64.urlsafe_b64decode(
            other.split(".")[1] + "=" * (-len(other.split(".")[1]) % 4)))["sub"]
        changed = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
        self.assertEqual(auth.status(f"{header}.{changed}.{signature}"), 401)
        self.assertEqual(auth.status(service.token("first@example.test", client="openlit")), 401)
        elsewhere = HostAccountAuth(f"http://login.example.test:{service.port}/auth/v1/", service.base + "/")
        self.assertEqual(elsewhere.status(token), 401)

    # Without the login service, the research API refuses rather than trusting the token.
    def test_unreachable_login_service_refuses(self):
        self.service.account("outage@example.test", ["researcher"])
        token = self.service.token("outage@example.test")
        offline = HostAccountAuth(self.service.issuer + "/", f"http://127.0.0.1:{free_port()}/auth/v1/")
        self.assertEqual(offline.status(token), 503)


@unittest.skipUnless(DOCKER_TESTS, "Set RUN_DOCKER_TESTS=1 to enable Docker tests.")
class WebUISignInTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE, LOGIN_IMAGE, WEBUI_IMAGE)

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(prefix="loaf-login-webui-")
        cls.addClassCleanup(folder.cleanup)
        cls.service = LoginService(Path(folder.name), webui=True)
        cls.addClassCleanup(cls.service.remove)
        cls.service.start()

    # Additive grants decide WebUI access; accounts own their chats; removing a grant ends the current session.
    def test_grants_private_chats_and_removal(self):
        service = self.service
        first = service.account("first@example.test", ["user", "researcher"])
        service.account("second@example.test", ["user"])
        service.account("admin@example.test", ["user", "admin"])
        for email, roles in (("research@example.test", ["researcher"]), ("operator@example.test", ["admin"]),
                             ("idp@example.test", ["rauthy_admin"])):
            service.account(email, roles)
            with self.subTest(roles=roles):
                self.assertNotIsInstance(service.webui_session(email), str)

        tokens = {name: service.webui_session(f"{name}@example.test") for name in ("first", "second", "admin")}
        self.assertTrue(all(isinstance(token, str) for token in tokens.values()), tokens)
        roles = {name: service.webui_call(token, "GET", "/api/v1/auths/")[1]["role"] for name, token in tokens.items()}
        self.assertEqual(roles, {"first": "user", "second": "user", "admin": "admin"})

        title = f"private-{uuid4().hex}"
        status, chat = service.webui_call(tokens["first"], "POST", "/api/v1/chats/new",
                                          {"chat": {"title": title, "messages": []}})
        self.assertEqual(status, 200)
        self.assertEqual(service.webui_call(tokens["first"], "GET", f"/api/v1/chats/{chat['id']}")[0], 200)
        found = service.webui_call(tokens["first"], "GET", f"/api/v1/chats/search?text={title}")[1]
        self.assertEqual([item["id"] for item in found], [chat["id"]])
        for name in ("second", "admin"):
            with self.subTest(reader=name):
                # A guessed ID, the listing and the search neither return nor reveal another account's chat.
                status, answer = service.webui_call(tokens[name], "GET", f"/api/v1/chats/{chat['id']}")
                self.assertNotEqual(status, 200)
                self.assertNotIn(title, str(answer))
                listed = service.webui_call(tokens[name], "GET", "/api/v1/chats/")[1]
                self.assertNotIn(chat["id"], [item["id"] for item in listed])
                status, found = service.webui_call(tokens[name], "GET", f"/api/v1/chats/search?text={title}")
                self.assertEqual((status, found), (200, []))
        self.assertNotEqual(service.webui_call(tokens["admin"], "GET", "/api/v1/chats/all/db")[0], 200)
        self.assertEqual(service.webui_call(tokens["admin"], "GET", "/api/v1/users/")[0], 200)

        header, payload, signature = tokens["second"].split(".")
        self.assertEqual(service.webui_call(f"{header}.{payload}.{signature[:-2]}AA", "GET", "/api/v1/auths/")[0],
                         401)
        service.update(first, "first@example.test", ["researcher"])
        self.assertEqual(service.webui_call(tokens["first"], "GET", "/api/v1/auths/")[0], 401)
        self.assertNotIsInstance(service.webui_session("first@example.test"), str)


# OpenLIT's dashboard behind loaf's gate, with unchanged upstream code.
@unittest.skipUnless(DOCKER_TESTS, "Set RUN_DOCKER_TESTS=1 to enable Docker tests.")
class OpenLitGateTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE, LOGIN_IMAGE, OPENLIT_IMAGE)

    def service(self, **options):
        folder = tempfile.TemporaryDirectory(prefix="loaf-login-openlit-")
        self.addCleanup(folder.cleanup)
        service = LoginService(Path(folder.name), openlit=True, **options)
        self.addCleanup(service.remove)
        service.start()
        return service, f"http://localhost:{service.openlit_port}"

    # A browser without a session gets neither OpenLIT's pages and scripts nor its own sign-in.
    def assert_closed(self, visit, url):
        for path in ("/", "/login", "/register", "/home", "/_next/static/chunks/webpack.js", "/api/auth/session",
                     "/api/auth/providers", "/api/organisation", "//login", "/_next/..%2flogin"):
            with self.subTest(path=path):
                status, _, text = visit(url + path)
                self.assertIn(status, (400, 401))
                self.assertNotIn("_next", text)
        # The published default account does not sign in through OpenLIT either.
        status, _, _ = visit(f"{url}/api/auth/callback/login", {"email": "user@openlit.io", "password": "openlituser"})
        self.assertEqual(status, 401)

    # A browser with a session sees the dashboard as OpenLIT's administrator, without OpenLIT's cookies.
    def assert_open(self, visit, jar, url):
        status, _, text = visit(f"{url}/api/auth/session")
        self.assertEqual((status, json.loads(text)["user"]["email"]), (200, "user@openlit.io"))
        # The root leads into the dashboard and never to OpenLIT's login.
        status, headers, text = visit(f"{url}/home")
        self.assertEqual(status, 200, headers.get("Location"))
        self.assertIn("_next/static", text)
        self.assertEqual({cookie.name for cookie in jar if "openlit" in cookie.name or "next-auth" in cookie.name},
                         {f"loaf-openlit-{urlsplit(url).port}"})

    # Only the current admin grant opens the dashboard, until it is removed or the browser signs out.
    def test_the_admin_grant_opens_the_dashboard(self):
        service, url = self.service()
        admin = service.account("admin@example.test", ["admin"])
        service.account("user@example.test", ["user", "researcher"])
        service.account("idp@example.test", ["rauthy_admin"])

        for email in ("user@example.test", "idp@example.test"):
            with self.subTest(email=email):
                status, _, visit = service.browser_sign_in(email, f"{url}/loaf/sign-in")
                self.assertEqual(status, 403)
                self.assert_closed(visit, url)

        status, jar, visit = service.browser_sign_in("admin@example.test", f"{url}/loaf/sign-in")
        self.assertEqual(status, 303)
        self.assert_open(visit, jar, url)

        # Another site's request does not act with the session.
        status, _, _ = visit(f"{url}/api/auth/signout", {}, {"Origin": "http://evil.example.test"})
        self.assertEqual(status, 403)

        service.update(admin, "admin@example.test", ["user"])
        self.assert_closed(visit, url)
        service.update(admin, "admin@example.test", ["admin"])
        self.assert_open(visit, jar, url)
        self.assertEqual(visit(f"{url}/api/auth/signout", {}, {"Origin": url})[0], 200)
        self.assert_closed(visit, url)

    # Without the login service, the deployment's password opens the dashboard, also after a restart of OpenLIT.
    def test_the_local_password_opens_the_dashboard(self):
        service, url = self.service(login=False)
        password = insight.read_secrets(insight.secret_file(service.settings, service.project, "openlit"),
                                        "openlit")["LOAF_OPENLIT_ADMIN_PASSWORD"]
        for restart in (False, True):
            if restart:
                service.compose("restart", "insight-openlit")
                service.compose("up", "-d", "--wait", "--no-deps", "insight-openlit")
            jar = CookieJar()
            browser = build_opener(ProxyHandler({}), HTTPCookieProcessor(jar), NoRedirect())

            def visit(target, body=None, headers=None):
                data = None if body is None else urlencode(body).encode()
                try:
                    with browser.open(Request(target, data=data, headers=headers or {}), timeout=30) as reply:
                        return reply.status, reply.headers, reply.read().decode()
                except HTTPError as error:
                    with error:
                        return error.code, error.headers, error.read().decode()

            self.assert_closed(visit, url)
            for wrong in ("openlituser", "", password[:-1]):
                self.assertEqual(visit(f"{url}/loaf/sign-in", {"password": wrong})[0], 403)
            self.assertEqual(visit(f"{url}/loaf/sign-in", {"password": password})[0], 303)
            self.assert_open(visit, jar, url)
