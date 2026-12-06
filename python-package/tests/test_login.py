"""The login service: settings, secrets, certificates, runtime files and the sign-in switch of Open WebUI."""

from contextlib import closing, redirect_stderr, redirect_stdout
import dataclasses
import importlib.util
import io
import json
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from loaf import cli, config, login, transfer
from tests import StockDefaultsTestCase

DATA = Path(__file__).resolve().parents[1] / "src/loaf/data"
HAS_OPENSSL = shutil.which("openssl") is not None


# Import one Open WebUI helper script from the packaged data directory.
def load_script(name: str, label: str):
    spec = importlib.util.spec_from_file_location(label, DATA / "docker/open-webui" / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class WebUIFerryLoginTests(unittest.TestCase):
    def test_inference_assertion_uses_the_authenticated_subject_and_internal_origin(self):
        identity = load_script("inference_identity.py", "inference_identity_test")
        origin = "http://ferry-inference:8090"
        issuer = "https://login.example.test/auth/v1"
        with tempfile.TemporaryDirectory() as directory:
            key = b"inference test key" * 2
            path = Path(directory) / "key"
            path.write_bytes(key)
            user = SimpleNamespace(id="local", oauth={"oidc": {"sub": "A" * 24}})
            actor = SimpleNamespace(auth_type="jwt", user=user,
                                    claims={"loaf_issuer": issuer, "auth_method": "oauth"})
            request = SimpleNamespace(state=actor, headers={identity.HEADER: "browser input"})
            with (mock.patch.object(identity, "ORIGIN", origin), mock.patch.object(identity, "ISSUER", issuer),
                  mock.patch.object(identity, "KEY_FILE", str(path)),
                  mock.patch.object(identity.time, "time", return_value=200)):
                supplied = {identity.HEADER.lower(): "untrusted", "Authorization": "existing backend key"}
                headers, local = identity.forwarded_headers(supplied, origin + "/api/chat", "POST", request, user)
                self.assertTrue(local)
                self.assertEqual(list(headers), [identity.HEADER])
                token = headers[identity.HEADER]
                self.assertEqual(identity.authenticate(key, origin, token, "POST", "/api/chat"),
                                 identity.sha256(f"{issuer}/\0{'A' * 24}".encode()).hexdigest())
                for audience, method, target in ((origin + "-other", "POST", "/api/chat"),
                                                  (origin, "GET", "/api/chat"), (origin, "POST", "/api/tags")):
                    self.assertIsNone(identity.authenticate(key, audience, token, method, target))
                self.assertIsNone(identity.authenticate(b"x" * 32, origin, token, "POST", "/api/chat"))
                with mock.patch.object(identity.time, "time", return_value=230):
                    self.assertIsNone(identity.authenticate(key, origin, token, "POST", "/api/chat"))
                self.assertEqual(identity.forwarded_headers(supplied, origin + ".example.test/api/chat",
                                                             "POST", request, user),
                                 ({"Authorization": "existing backend key"}, False))
                actor.auth_type = "api_key"
                self.assertEqual(identity.forwarded_headers(supplied, origin + "/api/chat", "POST", request, user),
                                 ({}, True))

    def test_chat_and_webui_administration_require_explicit_grants(self):
        policy = load_script("ferry_login.py", "webui_role_policy")
        for roles in (None, "user", [], ["admin"], ["researcher"], ["rauthy_admin"], ["ferry_user"]):
            with self.subTest(roles=roles):
                self.assertIsNone(policy.webui_role({"roles": roles}))
        self.assertEqual(policy.webui_role({"roles": ["user", "researcher", "rauthy_admin"]}), "user")
        self.assertEqual(policy.webui_role({"roles": ["user", "admin"]}), "admin")

    def test_webui_session_is_bound_to_sso_issuer_role_and_sign_in_time(self):
        policy = load_script("ferry_login.py", "webui_session_policy")
        issuer = "https://login.example.test/auth/v1"
        valid = {"typ": "session", "auth_method": "oauth", "loaf_issuer": issuer,
                 "loaf_webui_role": "user", "loaf_oauth_session": "session-id", "auth_time": 3100}
        with mock.patch.object(policy, "ISSUER", issuer), mock.patch.object(policy.time, "time", return_value=4800):
            self.assertTrue(policy.valid_session(valid, "user"))
            self.assertFalse(policy.valid_session(valid, "admin"))
            for overrides in ({"loaf_issuer": ""}, {"typ": "automation"}, {"auth_method": "password"},
                              {"auth_time": 3000}, {"auth_time": 4900}, {"loaf_webui_role": None},
                              {"loaf_oauth_session": None}):
                with self.subTest(overrides=overrides):
                    self.assertFalse(policy.valid_session({**valid, **overrides}, "user"))


class LoginSettingsTests(StockDefaultsTestCase):
    # Isolate project config so each test controls the login section.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf login ")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        self.config_dir = self.project / "config"
        self.config_dir.mkdir()
        self.path = self.config_dir / "config.ini"

    # Load settings from the given INI text.
    def load(self, text: str) -> config.Settings:
        self.path.write_text(text, encoding="utf-8")
        return config.load(self.config_dir)

    # By default each application keeps its own sign-in, with no login assets.
    def test_defaults_keep_each_application_signing_in_on_its_own(self):
        settings = config.Settings()
        self.assertFalse(settings.login_enabled)
        self.assertEqual(login.compose_files(settings), ())
        self.assertEqual(login.compose_variables(settings, self.project, "loaf"),
                         {"LOAF_ADMIN_EMAIL": "admin@loaf.localhost"})

    # A blank tls_host is the deployment namespace below localhost, also one chosen on the command line.
    def test_blank_tls_host_follows_the_namespace(self):
        settings = self.load("[launcher]\nnamespace = lab\n[login]\ntls_host =\n")
        self.assertEqual(login.admin_email(settings), "admin@loaf-lab.localhost")
        self.assertEqual(config.load(self.config_dir, namespace_name="").login_tls_host, "loaf.localhost")
        self.assertEqual(login.compose_variables(settings, self.project, "loaf-lab"),
                         {"LOAF_ADMIN_EMAIL": "admin@loaf-lab.localhost"})

    # URLs and hosts are normalized; derived issuer and admin email follow.
    def test_valid_settings_are_normalised(self):
        settings = self.load("[login]\nenabled = true\nurl = HTTPS://Login.Example.Test/\nsubnet = 198.18.4.0/24\n"
                             "tls_host = Login.Example.Test\nwebui_url = https://chat.example.org/\n")
        self.assertEqual((settings.login_url, settings.login_subnet, settings.login_tls_host),
                         ("https://login.example.test", "198.18.4.0/24", "login.example.test"))
        self.assertEqual(login.webui_url(settings), "https://chat.example.org")
        self.assertEqual(login.issuer(settings), "https://login.example.test/auth/v1")
        self.assertEqual(login.admin_email(settings), "admin@login.example.test")
        variables = login.compose_variables(settings, self.project, "loaf")
        self.assertEqual(variables["LOAF_ADMIN_EMAIL"], "admin@login.example.test")
        self.assertEqual(variables["LOAF_LOGIN_RAUTHY_ENV"], str(Path(variables["LOAF_LOGIN_DIR"]) / "rauthy.env"))
        # Behind a reverse proxy, Rauthy serves the proxy on plain http and the containers on https.
        self.assertEqual({key: variables[key] for key in login.listener(settings)},
                         {"LOAF_LOGIN_SCHEME": "http_https", "LOAF_LOGIN_HTTP_PORT": str(login.PROXY_PORT),
                          "LOAF_LOGIN_HTTPS_PORT": "443", "LOAF_LOGIN_PUB_URL": "login.example.test",
                          "LOAF_LOGIN_ORIGIN": "https://login.example.test:443",
                          "LOAF_LOGIN_COOKIE_MODE": "host"})

    # The default localhost URL works without editing /etc/hosts.
    def test_default_url_needs_no_hosts_entry(self):
        settings = self.load("[login]\nenabled = true\nport = 3200\n")
        self.assertEqual(login.url(settings), "http://login.localhost:3200")
        self.assertEqual(login.admin_email(settings), "admin@loaf.localhost")
        variables = login.compose_variables(settings, self.project, "loaf")
        self.assertEqual(variables["LOAF_ADMIN_EMAIL"], "admin@loaf.localhost")
        self.assertFalse(login.behind_proxy(settings))
        self.assertEqual(login.listener(settings),
                         {"LOAF_LOGIN_SCHEME": "http", "LOAF_LOGIN_HTTP_PORT": "3200", "LOAF_LOGIN_HTTPS_PORT": "8443",
                          "LOAF_LOGIN_PUB_URL": "login.localhost:3200",
                          "LOAF_LOGIN_ORIGIN": "http://login.localhost:3200",
                          "LOAF_LOGIN_COOKIE_MODE": "danger-insecure"})

    # loaf's Langfuse image accepts a dotless domain, so Langfuse's owner is the login administrator on localhost.
    def test_langfuse_shares_an_administrator_on_a_dotless_host(self):
        settings = self.load("[login]\nenabled = true\ntls_host = localhost\n")
        variables = login.compose_variables(settings, self.project, "loaf")
        self.assertEqual(variables["LOAF_ADMIN_EMAIL"], "admin@localhost")

    # A plain http URL must name the port that the service actually publishes.
    def test_plain_http_url_names_the_published_port(self):
        settings = self.load("[login]\nenabled = true\nurl = http://login.example.test:3100\n")
        self.assertEqual(login.issuer(settings), "http://login.example.test:3100/auth/v1")
        with self.assertRaisesRegex(config.ConfigError, "publishes"):
            self.load("[login]\nenabled = true\nurl = http://login.example.test:3200\n")

    # HTTPS requires a matching tls_host for the certificate.
    def test_an_https_url_needs_the_matching_tls_host(self):
        with self.assertRaisesRegex(config.ConfigError, "tls_host must be login.example.test"):
            self.load("[login]\nenabled = true\nurl = https://login.example.test\n")
        settings = self.load("[login]\nenabled = true\nurl = https://login.example.test\n"
                             "tls_host = login.example.test\n")
        self.assertEqual(settings.login_tls_host, "login.example.test")

    # Invalid values fail with a message naming the expected form.
    def test_invalid_settings_name_the_expected_value(self):
        for text, message in (
            ("url = http://localhost:3100", "DNS name that has a dot"),
            ("url = login.example.org", "DNS name that has a dot"),
            ("url = https://login.example.org/auth", "no path"),
            ("url = https://login.example.org:99999", "valid port"),
            ("subnet = 10.0.0.0/24", "outside the private"),
            ("subnet = 172.20.0.0/16", "outside the private"),
            ("subnet = 198.18.0.0/29", "at least 16 addresses"),
            ("subnet = fd00::/64", "IPv4 network"),
            ("tls_host = admin", "localhost or a real DNS name"),
            ("tls_host = login.local", "localhost or a real DNS name"),
            ("tls_host = login.localdomain", "localhost or a real DNS name"),
            ("webui_url = ftp://chat.example.org", "http or https URL"),
            ("webui_url = https://user:pass@chat.example.org", "without credentials"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(config.ConfigError, message):
                self.load(f"[login]\n{text}\n")

    # The login service requires Open WebUI's own authentication.
    def test_login_requires_webui_sign_in(self):
        with self.assertRaisesRegex(config.ConfigError, "auth"):
            self.load("[webui]\nauth = false\n[login]\nenabled = true\n")

    # Retired controller keys point users at their replacement names.
    def test_renamed_controller_keys_name_their_new_names(self):
        for old, new in (("api_port = 3102", "port"), ("api_bind_address = 127.0.0.1", "bind_address")):
            with self.subTest(old=old), self.assertRaisesRegex(
                    config.ConfigError, rf"\[research.controller\] {old.split()[0]} is now "
                                        rf"\[research.controller\] {new}\."):
                self.load(f"[research.controller]\n{old}\n")


class SecretsCommandTests(StockDefaultsTestCase):
    # Prepare a project config plus the secret file paths it references.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf secrets ")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        self.config = self.project / "config"
        self.config.mkdir()
        self.path = self.config / "config.ini"
        self.login = self.config / "login.env"
        self.terminal = self.config / "terminal-server.key"
        self.langfuse = self.config / "insight-langfuse.env"

    # Write the project config used by the secrets command.
    def write(self, text: str) -> None:
        self.path.write_text(text, encoding="utf-8")

    # Run `loaf secrets` with captured streams and optional stdin.
    def run_secrets(self, *options: str, stdin=None):
        output, error = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(error), \
                mock.patch("sys.stdin", stdin if stdin is not None else io.StringIO()):
            status = cli.main(["--project-dir", str(self.project), "--config-dir", str(self.config),
                               "secrets", *options])
        return status, output.getvalue(), error.getvalue()

    # The default listing names secret sources without printing values.
    def test_default_lists_where_the_login_secrets_are(self):
        self.write("[login]\nenabled = true\ntls_host = loaf.localhost\nsecret_file = config/login.env\n"
                   "[terminal_server]\nenabled = true\nsecret_file = config/terminal-server.key\n")
        self.login.write_text("ADMIN_PASSWORD=admin-password\nOPEN_WEBUI_SECRET=webui-secret\n"
                              "LANGFUSE_SECRET=langfuse-secret\nOPENLIT_SECRET=openlit-secret\n", encoding="utf-8")
        self.terminal.write_text("terminal-key\n", encoding="utf-8")
        status, output, _ = self.run_secrets()
        self.assertEqual(status, 0)
        self.assertIn("Rauthy administrator password", output)
        self.assertIn(f"{self.login} (ADMIN_PASSWORD)", output)
        self.assertIn("Open WebUI OIDC client secret", output)
        self.assertIn("Terminal server key", output)
        for value in ("admin-password", "webui-secret", "langfuse-secret", "openlit-secret", "terminal-key"):
            self.assertNotIn(value, output)

    # Verbose output on a pipe refuses to reveal values without explicit permission.
    def test_verbose_refuses_without_permission_on_a_pipe(self):
        self.write("[login]\nenabled = true\nsecret_file = config/login.env\n")
        self.login.write_text("ADMIN_PASSWORD=admin-password\n", encoding="utf-8")
        status, output, error = self.run_secrets("-v")
        self.assertEqual(status, 1)
        self.assertIn("Refusing to print secret values without --allow-secrets-printing.", error)
        self.assertNotIn("admin-password", output)

    # With permission, values print but certificate material stays hidden.
    def test_verbose_with_permission_prints_values_but_not_certificates(self):
        self.write("[login]\nenabled = true\nsecret_file = config/login.env\n")
        self.login.write_text("ADMIN_PASSWORD=admin-password\nOPEN_WEBUI_SECRET=webui-secret\n"
                              "CA_CERT=ca-certificate\nTLS_CERT=tls-certificate\nTLS_KEY=tls-key\n", encoding="utf-8")
        status, output, _ = self.run_secrets("-v", "--allow-secrets-printing")
        self.assertEqual(status, 0)
        self.assertIn("admin-password", output)
        self.assertIn("webui-secret", output)
        for value in ("ca-certificate", "tls-certificate", "tls-key"):
            self.assertNotIn(value, output)

    # The printing permission is only valid together with verbose mode.
    def test_permission_without_verbose_is_refused(self):
        self.write("[login]\nenabled = true\nsecret_file = config/login.env\n")
        self.login.write_text("ADMIN_PASSWORD=admin-password\n", encoding="utf-8")
        output, error = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(error), mock.patch("sys.stdin", io.StringIO()), \
                self.assertRaises(SystemExit) as raised:
            cli.main(["--project-dir", str(self.project), "--config-dir", str(self.config),
                      "secrets", "--allow-secrets-printing"])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("needs -v", error.getvalue())
        self.assertNotIn("admin-password", output.getvalue())

    # With login disabled, the listing describes the first-sign-up defaults.
    def test_login_disabled_lists_the_service_defaults(self):
        self.write("[login]\nenabled = false\n[research]\nenabled = true\n"
                   "[insight.langfuse]\nenabled = true\nsecret_file = config/insight-langfuse.env\n"
                   "[insight.openlit]\nenabled = true\n")
        self.langfuse.write_text("LANGFUSE_INIT_USER_PASSWORD=langfuse-password\n", encoding="utf-8")
        status, output, _ = self.run_secrets()
        self.assertEqual(status, 0)
        self.assertIn("Open WebUI at the first sign-up", output)
        self.assertIn(f"{self.langfuse} (LANGFUSE_INIT_USER_PASSWORD)", output)
        self.assertIn(f"{self.config / 'insight-openlit.env'} (LOAF_OPENLIT_ADMIN_PASSWORD)", output)
        self.assertIn("missing; run loaf setup insight-key", output)
        self.assertNotIn("openlituser", output)
        self.assertNotIn("langfuse-password", output)


class LoginPlanTests(StockDefaultsTestCase):
    # The login service is started and built only when enabled, and stopped otherwise.
    def test_serving_starts_and_builds_the_login_service_only_when_enabled(self):
        enabled = cli.plan("offline", login_server=True)
        disabled = cli.plan("offline", login_server=False)
        self.assertNotEqual(enabled, cli.plan("offline"))
        up = [step for step in enabled if step.arguments[:1] == ("up",)]
        self.assertTrue(up)
        self.assertIn(login.PROFILE, up[-1].profiles)
        self.assertIn(login.SERVICE, up[-1].arguments)
        self.assertIn("inference-online", enabled[0].arguments)
        self.assertNotIn("inference-offline", enabled[0].arguments)
        stopped = cli.plan("stop", serving="offline", login_server=True, stop_terminal=False)
        self.assertIn("inference-offline", stopped[-1].arguments)
        self.assertNotIn("inference-online", stopped[-1].arguments)
        self.assertIn(login.SERVICE, cli.plan("build", login_server=True)[0].arguments)
        self.assertNotIn(login.SERVICE, cli.plan("build", login_server=False)[0].arguments)
        self.assertFalse(any(login.SERVICE in step.arguments for step in disabled if step.arguments[:1] == ("up",)))
        # A disabled login service stops, so that turning it off takes effect at the next start.
        self.assertTrue(any(login.SERVICE in step.arguments for step in disabled
                            if step.arguments[:1] == ("stop",)))


class LoginTransferTests(StockDefaultsTestCase):
    # Login backups and images follow the login settings.
    def test_login_type_follows_its_settings(self):
        project = Path(tempfile.mkdtemp(prefix="loaf login transfer "))
        self.addCleanup(shutil.rmtree, project)
        self.assertNotIn("login", transfer.default_backup_types(project, terminal=False))
        self.assertIn("login", transfer.default_backup_types(project, terminal=False, login_enabled=True))
        self.assertNotIn("login", transfer.expand_types(["volumes"]))
        self.assertIn("login", transfer.expand_types(["volumes"], login_available=True))
        self.assertIn("login", transfer.SERVICE_TYPES)
        self.assertEqual(transfer.MANAGED_VOLUMES["login"], {"login": "data"})
        self.assertIn("loaf/login:v2", transfer.image_names("v2", include_login=True))
        self.assertNotIn("loaf/login:v2", transfer.image_names("v2"))


@unittest.skipUnless(HAS_OPENSSL, "needs the openssl command")
class LoginSecretTests(StockDefaultsTestCase):
    # Isolate the secret file used by each certificate test.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf login secrets ")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        self.path = self.project / "config/login.env"

    # Ensure the secret file for a host and return the command's output.
    def ensure(self, host: str = "login.loaf.test", **options) -> str:
        with redirect_stdout(io.StringIO()) as output:
            login.ensure_secrets(self.path, host, **options)
        return output.getvalue()

    # Run OpenSSL on PEM text and return its output.
    def openssl(self, *arguments: str, text: str) -> str:
        return subprocess.run(["openssl", *arguments], input=text, capture_output=True, text=True,
                              check=True).stdout

    # Secrets and certificates are created once and readable only by the owner.
    def test_secrets_are_created_once_and_owner_only(self):
        self.assertIn("Created", self.ensure())
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        values = login.read_secrets(self.path)
        self.assertEqual(set(values), set(login.SECRET_NAMES))
        self.assertTrue(all(len(values[name]) == 64 for name, _ in login.CLIENT_SECRETS.values()))
        self.assertIn("Kept", self.ensure())
        self.assertEqual(login.read_secrets(self.path), values)
        self.assertTrue(login.certificate_end(values))

    # The CA is constrained to the configured host and signs its leaf.
    def test_authority_signs_only_the_configured_host(self):
        self.ensure()
        values = login.read_secrets(self.path)
        authority = self.openssl("x509", "-noout", "-ext", "nameConstraints,basicConstraints",
                                 text=login.decode(values["CA_CERT"]))
        self.assertIn("DNS:login.loaf.test", authority)
        self.assertIn("CA:TRUE", authority)
        leaf = self.openssl("x509", "-noout", "-ext", "subjectAltName,basicConstraints",
                            text=login.decode(values["TLS_CERT"]))
        self.assertIn("DNS:login.loaf.test", leaf)
        self.assertIn("CA:FALSE", leaf)
        with tempfile.TemporaryDirectory() as folder:
            ca = Path(folder) / "ca.crt"
            ca.write_text(login.decode(values["CA_CERT"]), encoding="ascii")
            self.assertIn("OK", self.openssl("verify", "-CAfile", str(ca), text=login.decode(values["TLS_CERT"])))

    # Renewal keeps the CA; a host change replaces it but keeps the encryption key.
    def test_renewal_keeps_the_authority_and_a_new_host_replaces_it(self):
        self.ensure()
        first = login.read_secrets(self.path)
        self.assertIn("Issued a new certificate for", self.ensure(renew=True))
        renewed = login.read_secrets(self.path)
        self.assertEqual(renewed["CA_CERT"], first["CA_CERT"])
        self.assertNotEqual(renewed["TLS_CERT"], first["TLS_CERT"])
        self.assertEqual({key: renewed[key] for key in ("ENC_KEY", "ADMIN_PASSWORD", "OPEN_WEBUI_SECRET")},
                         {key: first[key] for key in ("ENC_KEY", "ADMIN_PASSWORD", "OPEN_WEBUI_SECRET")})
        self.assertIn("certificate authority", self.ensure("sso.loaf.test"))
        moved = login.read_secrets(self.path)
        self.assertEqual(moved["TLS_HOST"], "sso.loaf.test")
        self.assertNotEqual(moved["CA_CERT"], first["CA_CERT"])
        self.assertEqual(moved["ENC_KEY"], first["ENC_KEY"])

    # Unknown, missing or shell-like secret lines are rejected.
    def test_malformed_secret_files_are_refused(self):
        self.ensure()
        text = self.path.read_text(encoding="ascii")
        for broken, message in (
            (text.replace("ADMIN_PASSWORD=", "UNKNOWN="), "line"),
            ("\n".join(line for line in text.splitlines() if not line.startswith("ENC_KEY=")) + "\n", "missing"),
            (text.replace("ADMIN_PASSWORD=", "ADMIN_PASSWORD=$(id)"), "line"),
        ):
            with self.subTest(message=message):
                self.path.write_text(broken, encoding="ascii")
                with self.assertRaisesRegex(config.ConfigError, message):
                    login.read_secrets(self.path)

    # Runtime files carry only what each container needs, with tight modes.
    def test_runtime_files_hold_what_each_container_reads(self):
        self.ensure()
        settings = config.Settings(login_enabled=True, login_secret_file=Path("config/login.env"))
        directory = login.write_runtime(settings, self.project, "loaf-test")
        values = login.read_secrets(self.path)
        self.assertEqual(stat.S_IMODE(directory.stat().st_mode), 0o700)
        for name in ("rauthy.env", "open-webui.env", "langfuse.env", "openlit.env", "inference.key"):
            self.assertEqual(stat.S_IMODE((directory / name).stat().st_mode), 0o600, name)
        key = (directory / "inference.key").read_text()
        self.assertNotEqual(key, values["OPEN_WEBUI_SECRET"])
        self.assertEqual(len(bytes.fromhex(key)), 32)
        self.assertEqual((directory / "open-webui.env").read_text(),
                         f"OAUTH_CLIENT_SECRET={values['OPEN_WEBUI_SECRET']}\n")
        rauthy = (directory / "rauthy.env").read_text()
        self.assertIn(f"BOOTSTRAP_ADMIN_PASSWORD_PLAIN={values['ADMIN_PASSWORD']}\n", rauthy)
        self.assertIn("ENC_KEYS=loaf/", rauthy)
        chain = (directory / "service/tls.crt").read_text()
        self.assertEqual(chain.count("BEGIN CERTIFICATE"), 2)
        clients = {client["id"]: client for client in
                   json.loads((directory / "service/bootstrap/clients.json").read_text())}
        self.assertEqual(set(clients), set(login.CLIENT_SECRETS) | {"loaf-research"})
        self.assertFalse(clients["loaf-research"]["enabled"])
        self.assertEqual(clients["loaf-research"]["flows_enabled"], ["urn:ietf:params:oauth:grant-type:device_code"])
        self.assertNotIn("secret", clients["loaf-research"])
        self.assertEqual(clients["open-webui"]["redirect_uris"], ["http://localhost:3000/oauth/oidc/callback"])
        self.assertEqual(clients["open-webui"]["challenges"], ["S256"])
        self.assertIsNone(clients["openlit"]["challenges"])
        self.assertEqual(clients["langfuse"]["secret"], {"Plain": values["LANGFUSE_SECRET"]})
        self.assertFalse(clients["langfuse"]["enabled"])
        self.assertEqual(json.loads((directory / "service/bootstrap/roles.json").read_text()),
                         [{"name": "researcher"}])

    # A certificate for another host is refused except for plain http URLs.
    def test_runtime_refuses_a_certificate_for_another_host(self):
        self.ensure()
        settings = config.Settings(login_enabled=True, login_url="https://sso.loaf.test",
                                   login_tls_host="sso.loaf.test", login_secret_file=Path("config/login.env"))
        with self.assertRaisesRegex(login.LoginError, "loaf setup login-key"):
            login.write_runtime(settings, self.project, "loaf-test")
        # Browsers never see the certificate with a plain http URL, so its name does not matter there.
        login.write_runtime(dataclasses.replace(settings, login_url="http://sso.loaf.test:3100",
                                                login_tls_host="other.example.test"),
                            self.project, "loaf-test")


class WebuiLoginSwitchTests(StockDefaultsTestCase):
    # The Open WebUI sign-in form follows the login service and restores prior choices.
    def test_sign_in_form_follows_the_login_service(self):
        connections = load_script("mcpo_connections.py", "loaf_login_connections_test")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "webui.db"
            marker = Path(folder) / connections.LOGIN_MARKER
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value JSON)")
                db.executemany("INSERT INTO config VALUES (?, ?)", (
                    (connections.LOGIN_FORM_KEY, "true"), (connections.SIGNUP_KEY, "true")))
                db.commit()

                # Read one JSON-valued Open WebUI config key.
                def value(key):
                    return json.loads(db.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone()[0])

                # Without the login service and without the marker an administrator's choice stays.
                connections.environment({}, path)
                self.assertTrue(value(connections.LOGIN_FORM_KEY))
                self.assertFalse(marker.exists())
                # The login service turns off the form and sign-up even when the settings sync is disabled.
                connections.environment({"LOAF_LOGIN_CA_FILE": "/run/loaf-login/ca.crt",
                                         "LOAF_WEBUI_DISABLE_STARTUP_CONFIG_SYNC": "true"}, path)
                self.assertFalse(value(connections.LOGIN_FORM_KEY))
                self.assertFalse(value(connections.SIGNUP_KEY))
                self.assertTrue(marker.exists())
                # Turning it off again restores the form and sign-up that loaf turned off.
                connections.environment({}, path)
                self.assertTrue(value(connections.LOGIN_FORM_KEY))
                self.assertTrue(value(connections.SIGNUP_KEY))
                self.assertFalse(marker.exists())

    # WebUI trusts the login CA in addition to its public bundles.
    def test_webui_trusts_the_login_authority_besides_the_public_ones(self):
        start = load_script("start-webui.py", "loaf_login_start_webui_test")
        with tempfile.TemporaryDirectory() as folder:
            bundle = Path(folder) / "bundle.pem"
            self.assertEqual(start.trust_login({"PATH": "/bin"}, bundle), {"PATH": "/bin"})
            missing = {"LOAF_LOGIN_CA_FILE": str(Path(folder) / "absent.crt")}
            self.assertEqual(start.trust_login(missing, bundle), missing)
            try:
                import certifi
            except ImportError:
                self.skipTest("needs certifi, which the Open WebUI image provides")
            authority = Path(folder) / "ca.crt"
            authority.write_text("-----BEGIN CERTIFICATE-----\nloaf\n-----END CERTIFICATE-----\n")
            environment = start.trust_login({"LOAF_LOGIN_CA_FILE": str(authority)}, bundle)
            self.assertEqual(environment["SSL_CERT_FILE"], str(bundle))
            self.assertEqual(environment["REQUESTS_CA_BUNDLE"], str(bundle))
            text = bundle.read_text()
            self.assertTrue(text.startswith(Path(certifi.where()).read_text()[:64]))
            self.assertTrue(text.endswith(authority.read_text()))


# Standalone discovery entry point for the login tests.
if __name__ == "__main__":
    unittest.main()
