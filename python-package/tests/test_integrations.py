"""Check integration output through the CLI without starting services."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from loaf import cli, config
from tests import ROOT, StockDefaultsTestCase


class IntegrationTests(StockDefaultsTestCase):
    # Isolate a project whose paths contain characters that need quoting.
    def setUp(self):
        folder = TemporaryDirectory(prefix="loaf % $ project ")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        self.config = self.project / "config dir"
        self.config.mkdir()
        (self.config / "config.ini").write_text(
            "[launcher]\nnamespace = demo\n[webui]\nbind_address = ::\nport = 3100\n", encoding="utf-8",
        )

    # Render one integration and assert it never invokes Docker.
    def generate(self, mode, *options):
        with (
            redirect_stdout(StringIO()) as output,
            redirect_stderr(StringIO()) as errors,
            patch("loaf.cli.subprocess.run") as run,
        ):
            self.assertEqual(cli.main([
                "--project-dir", str(self.project), "--config-dir", str(self.config), "integration", mode, *options,
            ]), 0)
        run.assert_not_called()
        self.assertEqual(errors.getvalue(), "")
        self.assertFalse((self.project / ".run.lock").exists())
        return output.getvalue()

    # Tether instructions are printed locally, with the release download link.
    def test_tether_prints_installation_and_release_link_without_compose(self):
        instructions = self.generate("tether")
        self.assertIn("https://github.com/open-webui/tether/releases\n", instructions)
        self.assertIn("sudo apt install ./tether_amd64.deb", instructions)
        self.assertIn("Connect to Open WebUI", instructions)

    # Both proxy templates point at the configured bind address and port.
    def test_reverse_proxies_fill_in_the_selected_backend(self):
        for proxy, target, upgrade in (
            ("nginx", "proxy_pass http://[::1]:3100;", "proxy_set_header Upgrade $http_upgrade;"),
            ("apache2", 'ProxyPass "/" "http://[::1]:3100/"', "upgrade=websocket"),
        ):
            with self.subTest(proxy=proxy):
                site = self.generate(proxy)
                self.assertIn(target, site)
                self.assertIn(upgrade, site)
                self.assertIn("Replace webui.example.invalid", site)
                self.assertIn("/path/to/fullchain.pem", site)
                self.assertIn("/path/to/privkey.pem", site)
        (self.config / "config.ini").write_text("[webui]\nbind_address = 0.0.0.0\n", encoding="utf-8")
        self.assertIn("proxy_pass http://127.0.0.1:3000;", self.generate("nginx"))
        self.assertIn("proxy_set_header X-Forwarded-For $remote_addr;", self.generate("nginx"))
        self.assertIn("RequestHeader unset X-Forwarded-For", self.generate("apache2"))

    # An HTTPS login URL gets its own proxy site, including a custom port.
    def test_reverse_proxies_add_the_login_site_for_an_https_login_url(self):
        (self.config / "config.ini").write_text(
            "[webui]\nauth = true\n[login]\nenabled = true\nport = 3200\nurl = https://login.example.org\n"
            "tls_host = login.example.org\n"
            "webui_url = https://chat.example.org\n", encoding="utf-8")
        site = self.generate("nginx")
        self.assertIn("server_name chat.example.org;", site)
        self.assertIn("server_name login.example.org;\n", site)
        self.assertIn("proxy_pass http://127.0.0.1:3200;", site)
        self.assertNotIn("webui.example.invalid", site)
        site = self.generate("apache2")
        self.assertIn("ServerName login.example.org\n", site)
        self.assertIn('ProxyPass "/" "http://127.0.0.1:3200/"', site)
        # A nonstandard https port is the proxy's listening port for that site.
        (self.config / "config.ini").write_text(
            "[webui]\nauth = true\n[login]\nenabled = true\nurl = https://login.example.org:8443\n"
            "tls_host = login.example.org\n",
            encoding="utf-8")
        site = self.generate("nginx")
        self.assertIn("listen 8443 ssl;\n    server_name login.example.org;\n", site)
        self.assertIn("<VirtualHost *:8443>\n    ServerName login.example.org\n", self.generate("apache2"))
        # The default http://login.localhost URL needs no proxy site.
        (self.config / "config.ini").write_text("[webui]\nauth = true\n[login]\nenabled = true\n", encoding="utf-8")
        self.assertNotIn("login", self.generate("nginx").split("map $http_upgrade")[1])

    # Enabled dashboards with an https url get their own site; without one, a comment names the setting.
    def test_reverse_proxies_add_the_enabled_research_dashboards(self):
        (self.config / "config.ini").write_text(
            "[research]\nenabled = manual\n[insight.langfuse]\nenabled = manual\nurl = https://traces.example.org\n"
            "[insight.openlit]\nenabled = manual\nport = 3400\n", encoding="utf-8")
        site = self.generate("nginx")
        self.assertIn("server_name traces.example.org;\n", site)
        self.assertIn("proxy_pass http://127.0.0.1:3200;", site)
        self.assertIn("# OpenLIT is not included: set [insight.openlit] url = https://NAME", site)
        self.assertNotIn("3400", site)
        (self.config / "config.ini").write_text(
            "[research]\nenabled = manual\n[insight.langfuse]\nenabled = false\nurl = https://traces.example.org\n"
            "[insight.openlit]\nenabled = true\nbind_address = ::\nport = 3400\n"
            "url = https://dashboards.example.org:8443\n", encoding="utf-8")
        site = self.generate("apache2")
        self.assertIn("<VirtualHost *:8443>\n    ServerName dashboards.example.org\n", site)
        self.assertIn('ProxyPass "/" "http://[::1]:3400/"', site)
        self.assertNotIn("traces.example.org", site)
        self.assertNotIn("is not included", site)
        # The dashboards follow their own sections, also with research off.
        (self.config / "config.ini").write_text(
            "[research]\nenabled = false\n[insight.openlit]\nenabled = true\nurl = https://dashboards.example.org\n",
            encoding="utf-8")
        self.assertIn("server_name dashboards.example.org;", self.generate("nginx"))
        # The url names the proxy's https address, never a plain http one or a path.
        for value in ("http://dashboards.example.org", "https://dashboards.example.org/openlit", "https://localhost"):
            with self.subTest(url=value), self.assertRaises(ValueError):
                config.public_url_value(value)
        self.assertIsNone(config.public_url_value(" "))

    # Unknown or missing integration names exit with usage guidance.
    def test_integration_requires_a_supported_name(self):
        for arguments, message in (
            (["integration"], "integration requires a name"),
            (["integration", "unknown"], "invalid choice"),
            (["status", "continue"], "with loaf integration"),
        ):
            with self.subTest(arguments=arguments), redirect_stderr(StringIO()) as errors:
                with self.assertRaises(SystemExit) as failure:
                    cli.main(arguments)
                self.assertEqual(failure.exception.code, 2)
                self.assertIn(message, errors.getvalue())

    # The unit pins project, config and namespace for start and stop.
    @unittest.skipUnless(sys.platform == "linux", "systemd integration requires Linux")
    def test_systemd_uses_project_and_pins_the_namespace_for_start_and_stop(self):
        (self.project / "config").mkdir(exist_ok=True)
        (self.project / "config/config.ini").touch()
        unit = self.generate("systemd")
        # The sections come in systemd's usual order.
        self.assertEqual(re.findall(r"(?m)^\[(\w+)\]$", unit), ["Unit", "Service", "Install"])
        self.assertTrue(unit.endswith("[Install]\nWantedBy=multi-user.target\n"))
        self.assertIn("Type=exec\n", unit)
        self.assertNotIn("RemainAfterExit", unit)
        self.assertIn("WorkingDirectory=" + str(self.project).replace("%", "%%") + "\n", unit)
        for key, mode in (("ExecStart", "offline --attach"), ("ExecStop", "stop")):
            line, = [line for line in unit.splitlines() if line.startswith(key + "=")]
            self.assertIn('"--config-dir" "' + str(self.config).replace("%", "%%") + '"', line)
            self.assertIn('"--namespace" "demo"', line)
            self.assertTrue(line.endswith(" " + mode))
        self.assertIn('"--namespace="', self.generate("systemd", "--namespace="))
        # Like the packaged unit, it needs Docker and leaves the terminal server time to stop its chats.
        self.assertIn("Requires=docker.service\nAfter=docker.service network-online.target\n", unit)
        self.assertIn("TimeoutStopSec=90\n", unit)
        packaged = (ROOT / "python-package/src/loaf/data/packaging/debian/loaf.service").read_text(encoding="utf-8")
        self.assertIn("TimeoutStopSec=90\n", packaged)
        # A host without NVIDIA GPU access serves on CPU.
        start, = [line for line in self.generate("systemd", "--cpu").splitlines() if line.startswith("ExecStart=")]
        self.assertTrue(start.endswith(" offline --cpu --attach"), start)

    # Continue points at the WebUI URL and only the selected model IDs.
    def test_continue_uses_the_webui_url_and_selected_ollama_ids(self):
        (self.config / "models.ini").write_text(
            "[models.chat]\nmodel = hf.co/owner/chat:Q4\nname = Chat\n"
            "[models.edit]\nmodel = hf.co/owner/edit\n"
            "[models.apply]\nmodel = hf.co/owner/apply:Q5\n", encoding="utf-8",
        )
        yaml = self.generate("continue")
        for model_id in ("Chat:latest", "hf.co/owner/edit:latest", "hf.co/owner/apply:Q5"):
            self.assertIn(f'model: "{model_id}"', yaml)
        self.assertEqual(yaml.count('apiBase: "http://[::1]:3100/api"'), 3)
        self.assertEqual(yaml.count("apiKey: REPLACE_WITH_OPEN_WEBUI_API_KEY"), 3)
        # Safe defaults: Continue's default roles and its own capability detection, with hints to widen them.
        self.assertEqual(yaml.count("    roles: [chat, edit, apply, summarize]\n"), 3)
        self.assertEqual(yaml.count("    # capabilities: [tool_use, image_input]\n"), 3)
        for role in ("embed", "rerank", "autocomplete"):
            self.assertNotIn(role, "".join(line for line in yaml.splitlines(True) if not line.startswith("#")))
        self.assertIn("# - autocomplete needs a code model", yaml)
        override = self.project / "override.ini"
        override.write_text("[models.default]\nmodel = hf.co/owner/override\n", encoding="utf-8")
        yaml = self.generate("continue", "--models-file", str(override))
        self.assertIn('model: "hf.co/owner/override:latest"', yaml)
        self.assertNotIn('model: "Chat:latest"', yaml)

    # Kilo config keeps the API key in the environment, never in JSON.
    def test_kilo_uses_selected_models_and_keeps_the_api_key_out_of_jsonc(self):
        (self.config / "models.ini").write_text(
            "[models.chat]\nmodel = hf.co/owner/chat:Q4\nname = Chat\n"
            "[models.code]\nmodel = hf.co/owner/code\n", encoding="utf-8",
        )
        with (self.config / "config.ini").open("a", encoding="utf-8") as settings:
            settings.write("\n[ollama]\ncontext_length = 8192\n")

        def parse(output):
            self.assertIn("// Merge this file into Kilo Code's Global Config", output)
            return json.loads("\n".join(line for line in output.splitlines() if not line.startswith("//")))

        with patch.dict("os.environ", OPEN_WEBUI_API_KEY="fixture-key"):
            output = self.generate("kilo")
        self.assertNotIn("fixture-key", output)
        settings = parse(output)
        self.assertEqual(settings["model"], "loaf/Chat:latest")
        self.assertEqual(settings["small_model"], settings["model"])
        self.assertEqual(settings["default_agent"], "code")
        self.assertEqual(settings["$schema"], "https://app.kilo.ai/config.json")
        self.assertIs(settings["autoupdate"], False)
        self.assertIs(settings["indexing"]["enabled"], True)
        self.assertEqual(settings["reasoning_display"], "headline")
        self.assertEqual(settings["experimental"], {
            "batch_tool": True, "continue_loop_on_deny": True, "openTelemetry": False,
        })
        permissions = settings["permission"]
        self.assertEqual(list(permissions), ["bash"])
        self.assertEqual(next(iter(permissions["bash"].items())), ("*", "ask"))
        self.assertEqual(permissions["bash"]["git --no-optional-locks -c core.fsmonitor=false status --short"], "allow")
        provider = settings["provider"]["loaf"]
        self.assertEqual(provider["npm"], "@ai-sdk/openai-compatible")
        self.assertEqual(provider["options"], {
            "baseURL": "http://[::1]:3100/api", "apiKey": "{env:OPEN_WEBUI_API_KEY}",
        })
        self.assertEqual(list(provider["models"]), ["Chat:latest", "hf.co/owner/code:latest"])
        self.assertEqual(provider["models"]["Chat:latest"], {
            "name": "Chat", "limit": {"context": 8192, "output": 2048},
        })
        override = self.project / "override.ini"
        override.write_text("[models.default]\nmodel = hf.co/owner/override:Q5\n", encoding="utf-8")
        settings = parse(self.generate("kilo", "--models-file", str(override)))
        self.assertEqual(settings["model"], "loaf/hf.co/owner/override:Q5")
        self.assertEqual(list(settings["provider"]["loaf"]["models"]), ["hf.co/owner/override:Q5"])
