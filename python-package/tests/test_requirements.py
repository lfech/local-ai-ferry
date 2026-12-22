# tests/test_requirements.py - Static contracts of requirements that no other fast test reads: the files of the images, Compose and Debian package.
"""Fast checks of docs/specification/requirements.md items that the shipped files decide alone.

Each test names its requirement IDs, so that `grep -rn "SYS-2" tests` finds the check.
"""

import contextlib
import io
import re
import stat
import tempfile
import unittest
from pathlib import Path

from loaf import accounts, luntu, store

from tests import DATA, ROOT

DOCKER = DATA / "docker"
DEBIAN = DATA / "packaging/debian"


# Text of every shipped file below the data directory that is not binary or generated.
def shipped_texts():
    for path in sorted(DATA.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and "node_modules" not in path.parts \
                and path.suffix in {".py", ".yml", ".sh", ".ini", ".js", ".ts", ".svelte", ".json", ""}:
            try:
                yield path, path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue


# The text of one service of compose.yml, up to the next service.
def service(name):
    compose = (DATA / "compose.yml").read_text(encoding="utf-8")
    return re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  \S|\Z)", compose, re.S | re.M).group(1)


class RequirementContractTests(unittest.TestCase):
    # WUI-3: Open WebUI's access control is never bypassed, so a new Ollama model stays administrator-only.
    def test_open_webui_never_bypasses_model_access_control(self):
        for path, text in shipped_texts():
            with self.subTest(path=path.name):
                self.assertNotIn("BYPASS_MODEL_ACCESS_CONTROL", text)

    # NET-5, SYS-1, SYS-2: both modes opt out of telemetry, offline Ollama has no cloud features and WebUI downloads nothing.
    def test_telemetry_is_opted_out_and_offline_mode_is_set(self):
        webui = (DOCKER / "open-webui/Dockerfile").read_text(encoding="utf-8")
        for setting in ("DO_NOT_TRACK=true", "SCARF_NO_ANALYTICS=true", "ANONYMIZED_TELEMETRY=false", "OFFLINE_MODE=true",
                        "HF_HUB_OFFLINE=1", "ENABLE_OPENAI_API=false"):
            self.assertIn(setting, webui)
        # The Ollama image refuses cloud features; only the online service may switch them on again.
        self.assertIn("OLLAMA_NO_CLOUD=1", (DOCKER / "ollama/Dockerfile").read_text(encoding="utf-8"))
        self.assertNotIn("OLLAMA_NO_CLOUD", service("ollama-offline"))
        self.assertIn("OLLAMA_NO_CLOUD", service("ollama-connected"))
        # The online WebUI differs from the offline one only by its two download switches.
        self.assertNotIn("OFFLINE_MODE", service("open-webui"))
        self.assertIn("OFFLINE_MODE", service("open-webui-online"))
        self.assertIn('TELEMETRY_ENABLED: "false"', service("insight-openlit-clickhouse") + service("insight-openlit"))
        self.assertIn("DO_NOT_TRACK=1", (DOCKER / "swift/Dockerfile").read_text(encoding="utf-8"))

    # WUI-2: no account, administrators included, reads or exports another account's chats.
    def test_administrators_cannot_read_or_export_chats(self):
        # Both WebUI services merge the shared settings (&webui-settings), where the switches live.
        text = (DATA / "compose.yml").read_text(encoding="utf-8")
        self.assertIn('ENABLE_ADMIN_CHAT_ACCESS: "false"', text)
        self.assertIn('ENABLE_ADMIN_EXPORT: "false"', text)
        self.assertIn("<<: *webui-settings", service("open-webui-online"))
        self.assertNotRegex((DATA / "compose.yml").read_text(encoding="utf-8"), r'ENABLE_ADMIN_(CHAT_ACCESS|EXPORT): "?true')

    # RUI-13: Luntu follows the system theme and pins light or dark only on request.
    def test_luntu_follows_the_system_theme(self):
        css = (DOCKER / "luntu/web/src/app.css").read_text(encoding="utf-8")
        self.assertIn("color-scheme: light dark;", css)
        self.assertIn("data-theme", css)

    # PKG-4: every build writes the LICENSE.txt of the bundle, and the checkout carries the project's own.
    def test_builds_carry_a_license_file(self):
        self.assertIn('bundle / "LICENSE.txt"', (ROOT / "scripts/build-release.sh").read_text(encoding="utf-8"))
        self.assertTrue((ROOT / "LICENSE.txt").is_file())

    # INS-3, CFG-5: the settings database creates every secret once and keeps it across later starts.
    def test_insight_secrets_are_created_once(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            folder_secrets = root / "secrets"
            folder_secrets.mkdir()
            database = store.Store(root / "loaf.db")
            self.addCleanup(database.close)
            password = luntu.fill(database, {}, folder_secrets)
            first = database.secrets()
            self.assertTrue({secret.id for secret in luntu.SECRETS} <= set(first))
            self.assertIsNotNone(password)
            # A later start keeps every existing value, including the first password.
            self.assertIsNone(luntu.fill(database, {}, folder_secrets))
            self.assertEqual(database.secrets(), first)
            self.assertEqual(database.secrets()[accounts.FIRST_PASSWORD], password)

    # SYS-2, NET-3: the offline services reach no outbound network, only online Ollama is on the connected bridge.
    def test_nothing_leaves_the_host_by_default(self):
        compose = (DATA / "compose.yml").read_text(encoding="utf-8")
        self.assertRegex(compose, r"(?m)^  inference:\n(.*\n)*?    internal: true")
        self.assertRegex(service("ollama-offline"), r"networks: \[inference\]")
        self.assertNotIn("connected", service("open-webui"))
        for name in ("research-ui", "luntu-runner"):
            self.assertNotRegex(service(name), r"networks:[^\n]*(web|connected)\b")
        # Every published port defaults to the loopback address (ACC-1: remote access is the administrator's choice).
        for published in re.findall(r'host_ip: "?\$?\{?[A-Z_]*:?-?([0-9.]+)\}?"?', compose):
            self.assertEqual(published, "127.0.0.1")

    # SYS-7, GEN-5: images change upstream code with nothing but loaf's own line-ending fixes.
    def test_no_dockerfile_patches_upstream_code(self):
        for path in sorted(DOCKER.glob("*/Dockerfile")):
            text = path.read_text(encoding="utf-8")
            with self.subTest(path=path.parent.name):
                for line in re.findall(r"sed -i\S* '([^']*)'", text):
                    self.assertEqual(line, r"s/\r$//")
                for forbidden in ("git apply", "patch -p", " patch "):
                    self.assertNotIn(forbidden, text)

    # REL-3: no research service reaches the chats volume or Open WebUI's database; no code path turns chats into datasets.
    def test_no_research_service_reads_chats(self):
        for name in ("research-ui", "luntu-runner", "research-ui-gate", "research-worker"):
            with self.subTest(service=name):
                self.assertNotRegex(service(name), r"\bchats\b")
        for path in sorted((DOCKER / "luntu").rglob("*.py")) + sorted((DOCKER / "swift").glob("*.py")):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("webui.db", text, path)
            self.assertNotIn("/app/backend/data", text, path)

    # RES-3, RUI-17: chat and research run together; export registration uses Ollama's create API, never unloads chat models.
    def test_research_services_never_address_ollama(self):
        destructive = re.compile(r"ollama\s+(?:stop|rm)\b|/api/(?:delete|generate|chat)\b"
                                 r"|docker\s+(?:compose\s+)?(?:stop|restart|kill|down)[^\n]*ollama", re.I)
        for path in sorted((DOCKER / "luntu").rglob("*.py")):
            text = path.read_text(encoding="utf-8")
            match = destructive.search(text)
            self.assertIsNone(match, f"{path}: {match and match.group(0)}")
        for name in ("research-ui", "luntu-runner", "research-ui-gate"):
            self.assertIsNone(destructive.search(service(name)), name)
            self.assertNotIn("research-llm", service(name))
        # Only the fixed measurement and export registration workers join research-llm.
        training = (DATA.parent / "training.py").read_text(encoding="utf-8")
        joining = [block.split("(", 1)[0] for block in re.split(r"(?m)^def ", training)[1:]
                   if "LLM_NETWORK" in block and "network=" in block]
        self.assertTrue(joining, "no measurement or registration worker joins research-llm")
        self.assertLessEqual(len(joining), 2, f"unexpected workers join research-llm: {joining}")
        for name in joining:
            self.assertRegex(name, r"measure|export|regist|import|create", f"unexpected worker joins research-llm: {name}")
            self.assertNotRegex(name, r"train|download|prepare", f"training worker joins research-llm: {name}")
        # compose.research-llm.yml joins only the serving Ollama services to that internal network.
        llm = (DATA / "compose.research-llm.yml").read_text(encoding="utf-8")
        services = [name for name, body in re.findall(r"^  (\S+):\n(.*?)(?=^  \S|\Z)", llm, re.S | re.M)
                    if "research-llm" in body]
        self.assertEqual(set(services), {"ollama-offline", "ollama-connected"})

    # RUI-17: the Release step has the model-name export form and its check/start/jobs hooks.
    def test_luntu_release_exports_through_a_typed_job(self):
        page = (DOCKER / "luntu/web/src/routes/trainings/[id]/+page.svelte").read_text(encoding="utf-8")
        for marker in ('data-testid="export-name"', 'data-testid="export-check"',
                       'data-testid="export-start"', 'data-testid="export-jobs"'):
            self.assertIn(marker, page)
        api = (DOCKER / "luntu/web/src/lib/api.ts").read_text(encoding="utf-8")
        for route in ("runs/${q(id)}/export", "runs/${q(id)}/export/check"):
            self.assertIn(route, api)

    # OLL-3: NVIDIA devices are reserved by default and the CPU overlay removes the reservation.
    def test_gpus_are_reserved_unless_the_cpu_overlay_removes_them(self):
        compose = (DATA / "compose.yml").read_text(encoding="utf-8")
        self.assertRegex(compose, r"driver: nvidia")
        self.assertIn("devices: !reset []", (DATA / "compose.cpu.yml").read_text(encoding="utf-8"))

    # CFG-6: the Debian package upgrades with apt without a config.ini conffile; secrets live in Luntu's volume.
    def test_the_debian_package_keeps_settings_and_the_terminal_key_over_upgrades(self):
        build = (ROOT / "scripts/build-deb.sh").read_text(encoding="utf-8")
        self.assertIn("conffiles = []", build)
        self.assertNotIn("config.ini", build)
        self.assertIn('(root / "DEBIAN/conffiles").write_text(', build)
        self.assertNotIn("terminal-server.secret", build.split("conffiles")[1].split("DEBIAN/conffiles")[0])
        postinst = (DEBIAN / "postinst").read_text(encoding="utf-8")
        # The first Luntu start creates the secrets in its volume; neither postinst nor an upgrade creates files.
        self.assertNotIn("terminal-server.secret", postinst)
        self.assertNotIn("terminal-server-key", postinst)
        self.assertNotIn("/usr/bin/loaf", postinst)

    # PKG-5: the upgrade guide has a section for each channel.
    def test_the_upgrade_guide_covers_every_channel(self):
        guide = (ROOT / "docs/upgrade.md").read_text(encoding="utf-8")
        for heading in ("## Upgrade a source checkout", "## Upgrade the standalone executable", "## Upgrade the Debian package"):
            self.assertIn(heading, guide)

    # ACC-1: each remote access route is documented, and publishing on the local network can be removed again.
    def test_remote_access_routes_are_documented(self):
        webui = (ROOT / "docs/open-webui.md").read_text(encoding="utf-8")
        for heading in ("### SSH forwarding", "### Reverse proxy for Open WebUI", "### Local network access"):
            self.assertIn(heading, webui)
        self.assertIn("## Remove local network publishing", (ROOT / "docs/local-network.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
