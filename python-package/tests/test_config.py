"""Project INI validation and launcher precedence without Docker."""

import configparser
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import call, MagicMock, patch

from loaf import assets, cli, config, setup
from loaf.testgroups import optional
from tests import TESTS_DIR, StockDefaultsTestCase

PIN = "a" * 40


# CFG-1, CFG-2, CFG-3, CFG-5, SYS-3, GEN-6, IMG-3, SRV-4, OLL-2, WUI-4, WUI-5
class ConfigTests(StockDefaultsTestCase):
    # Start from an empty project config so each test controls the INI content.
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf INI ")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        self.config_dir = self.project / "config"
        self.config_dir.mkdir()
        self.path = self.config_dir / config.LUNTU_CONFIG_NAME
        self.cli_path = self.config_dir / config.CLI_CONFIG_NAME
        self.path.touch()
        stored = patch.object(cli.luntu, "stored_settings", return_value=None)
        stored.start()
        self.addCleanup(stored.stop)

    # An empty project falls back to the documented built-in defaults.
    def test_missing_file_uses_built_in_defaults(self):
        settings = config.load(self.config_dir)
        self.assertEqual(settings, config.Settings())
        self.assertTrue(settings.auth)
        self.assertTrue(settings.api_keys_enable)
        self.assertEqual(settings.mcpo_tools, "all")

    # Configured relative paths must stay inside the project directory.
    def test_configured_paths_resolve_inside_the_project(self):
        source = Path("data/install-cache/deb/test-repository/apt-test-repository.list")
        portable = self.project / "portable"
        self.assertEqual(assets.deployment_path(portable, source), (portable / source).resolve())
        self.assertEqual(assets.deployment_path(portable, Path("config/models.ini")),
                         (portable / "config/models.ini").resolve())

    # The default signing key URL names the running release explicitly, since each release has its own key.
    def test_signing_key_url_names_the_current_release(self):
        version = assets.release_version().partition("+")[0]
        self.assertEqual(config.SIGNING_KEY_URL,
                         f"https://github.com/lfech/local-ai-ferry/releases/download/v{version}/loaf-signing-key.pem")
        with patch.object(assets, "release_version", return_value="9.8.7+local"):
            self.assertEqual(config.key_url_value(config.SIGNING_KEY_URL_TEMPLATE),
                             "https://github.com/lfech/local-ai-ferry/releases/download/v9.8.7/loaf-signing-key.pem")
            self.assertEqual(config.key_url_value("file:///srv/%RELEASE%/key.pem"), "file:///srv/9.8.7/key.pem")
            with self.assertRaisesRegex(ValueError, "https:// or file://"):
                config.key_url_value("http://example.test/%RELEASE%/key.pem")

    # Compose and Dockerfile fallbacks must equal the built-in image defaults.
    def test_compose_and_dockerfile_fallbacks_match_built_in_defaults(self):
        defaults = config.Settings()
        ref = config.image_reference
        self.assertEqual(config.load(assets.config_dir()), defaults)
        # Direct Compose calls and plain Docker builds use these fallbacks without loaf.
        docker = assets.DATA_DIR / "docker"
        for path, pattern, expected in (
            (assets.DATA_DIR / "compose.yml", r"LOAF_INI_OLLAMA_IMAGE:-([^}]+)\}", ref(defaults.ollama_image, defaults.ollama_image_hash)),
            (assets.DATA_DIR / "compose.yml", r"LOAF_INI_WEBUI_IMAGE:-([^}]+)\}", ref(defaults.webui_image, defaults.webui_image_hash)),
            (assets.DATA_DIR / "compose.yml", r"LOAF_TERMINAL_BASE_IMAGE:-([^}]+)\}",
             ref(defaults.terminal_server_image, defaults.terminal_server_image_hash)),
            (assets.DATA_DIR / "compose.yml", r"LOAF_TERMINAL_NETWORK:-([^}]+)\}", defaults.terminal_server_network),
            (assets.DATA_DIR / "compose.yml", r"LOAF_TERMINAL_APT_KEEP_DEFAULT_SOURCES:-([^}]+)\}",
             str(defaults.terminal_server_apt_keep_default_sources).lower()),
            (assets.DATA_DIR / "compose.yml", r"LOAF_TERMINAL_COMMAND_WAIT_SECONDS:-([^}]+)\}",
             str(defaults.terminal_server_command_wait_seconds)),
            (assets.DATA_DIR / "compose.yml", r"LOAF_TERMINAL_MAX_WORKSPACES:-([^}]+)\}",
             str(defaults.terminal_server_max_workspaces)),
            (assets.DATA_DIR / "compose.yml", r"LOAF_TERMINAL_MAX_WORKSPACES_PER_ACCOUNT:-([^}]+)\}",
             str(defaults.terminal_server_max_workspaces_per_account)),
            (assets.DATA_DIR / "compose.yml", r"LOAF_TERMINAL_SUBNET:-([^}]+)\}", defaults.terminal_server_subnet),
            (assets.DATA_DIR / "compose.yml", r"LOAF_TERMINAL_ROOT:-([^}]+)\}",
             str(defaults.terminal_server_root).lower()),
            (assets.DATA_DIR / "compose.yml", r"LOAF_WEB_SEARCH_BASE_IMAGE:-([^}]+)\}",
             ref(defaults.web_search_image, defaults.web_search_image_hash)),
            (assets.DATA_DIR / "compose.yml", r"LOAF_WEB_SEARCH_LANGUAGE:-([^}]+)\}", defaults.web_search_language),
            (assets.DATA_DIR / "compose.yml", r"LOAF_WEB_SEARCH_RESULT_COUNT:-([^}]+)\}",
             str(defaults.web_search_result_count)),
            (assets.DATA_DIR / "compose.yml", r"LOAF_INI_SWIFT_IMAGE:-([^}]+)\}",
             ref(defaults.swift_image, defaults.swift_image_hash)),
            (assets.DATA_DIR / "compose.yml", r"LOAF_INI_VLLM_IMAGE:-([^}]+)\}",
             ref(defaults.vllm_image, defaults.vllm_image_hash)),
            (docker / "swift/Dockerfile", r"ARG VLLM_IMAGE=(\S+)", ref(defaults.vllm_image, defaults.vllm_image_hash)),
            (assets.DATA_DIR / "compose.yml", r"LOAF_INI_OLLAMA_MODE:-([^}]+)\}", defaults.ollama_mode),
            (assets.DATA_DIR / "compose.yml", r"LOAF_INI_SWIFT_MODE:-([^}]+)\}", defaults.swift_mode),
            (assets.DATA_DIR / "compose.yml", r"LOAF_OPENLIT_BASE_IMAGE:-([^}]+)\}",
             ref(defaults.openlit_image, defaults.openlit_image_hash)),
            (assets.DATA_DIR / "compose.yml", r"LOAF_OPENLIT_CLICKHOUSE_BASE_IMAGE:-([^}]+)\}",
             ref(defaults.openlit_clickhouse_image, defaults.openlit_clickhouse_image_hash)),
            (docker / "ollama/Dockerfile", r"ARG OLLAMA_IMAGE=(\S+)", ref(defaults.ollama_image, defaults.ollama_image_hash)),
            (docker / "ollama/Dockerfile", r"ARG OLLAMA_MODE=(\S+)", defaults.ollama_mode),
            (docker / "swift/Dockerfile", r"ARG SWIFT_IMAGE=(\S+)", ref(defaults.swift_image, defaults.swift_image_hash)),
            (docker / "open-webui/Dockerfile", r"ARG OPEN_WEBUI_IMAGE=(\S+)", ref(defaults.webui_image, defaults.webui_image_hash)),
            (docker / "terminal-server/Dockerfile", r"ARG OPEN_TERMINAL_IMAGE=(\S+)",
             ref(defaults.terminal_server_image, defaults.terminal_server_image_hash)),
            (docker / "searxng/Dockerfile", r"ARG SEARXNG_IMAGE=(\S+)", ref(defaults.web_search_image, defaults.web_search_image_hash)),
            (docker / "insight-openlit-app/Dockerfile", r"ARG OPENLIT_IMAGE=(\S+)",
             ref(defaults.openlit_image, defaults.openlit_image_hash)),
            (assets.DATA_DIR / "compose.yml", r"LOAF_TELEMETRY_BASE_IMAGE:-([^}]+)\}",
             ref(defaults.telemetry_image, defaults.telemetry_image_hash)),
            (docker / "telemetry/Dockerfile", r"ARG TELEMETRY_IMAGE=(\S+)",
             ref(defaults.telemetry_image, defaults.telemetry_image_hash)),
            (docker / "insight-openlit/Dockerfile", r"ARG OPENLIT_CLICKHOUSE_IMAGE=(\S+)",
             ref(defaults.openlit_clickhouse_image, defaults.openlit_clickhouse_image_hash)),
        ):
            with self.subTest(path=path.name, pattern=pattern):
                self.assertEqual(set(re.findall(pattern, path.read_text(encoding="utf-8"))), {expected})

    # Paths, booleans and integers are read literally, without shell expansion.
    def test_ini_reads_literal_paths_and_typed_values(self):
        self.path.write_text(
            "[launcher]\nmodels_file = lists/%demo $new.ini\nwait_timeout = 450\ndocker_env_enable = yes\n"
            "[openwebui]\nbind_address = ::1\nport = 3100\n"
            "[online]\nenabled = yes\n"
            "[transfer]\ncompression_level = 0\n"
            "[open_terminal]\ncommand_wait_seconds = 0\n",
            encoding="utf-8-sig",
        )
        settings = config.load(self.config_dir)
        self.assertTrue(settings.docker_env_enable)
        self.assertEqual(settings.terminal_server_command_wait_seconds, 0)
        self.assertEqual(settings.compose_variables()["LOAF_TERMINAL_COMMAND_WAIT_SECONDS"], "0")
        self.assertEqual(settings.models_file, Path("lists/%demo $new.ini"))
        self.assertEqual(settings.wait_timeout, 450)
        self.assertTrue(settings.online)
        self.assertEqual(settings.compression_level, 0)
        self.assertEqual(settings.webui_url(), "http://[::1]:3100")

    # CFG-1, CFG-8: the settings database overrides files for database settings only, and refuses bad stored text.
    def test_settings_database_layers_over_files(self):
        self.cli_path.write_text("[launcher]\nnamespace = files\n[luntu]\nport = 3300\n")
        self.path.write_text("[launcher]\nmodels_file = files.ini\n[openwebui]\nport = 3100\n")
        stored = {"launcher.namespace": "database", "launcher.models_file": "stored.ini", "openwebui.port": "3200",
                  "luntu.port": "3400", "unknown.setting": "x", "webui.retired": "x"}
        settings = config.load(self.config_dir, stored=stored)
        self.assertEqual(settings.namespace_name, "files")
        self.assertEqual(settings.models_file, Path("stored.ini"))
        self.assertEqual(settings.port, 3200)
        # File-only settings stay on their CLI file values (CFG-8) and never enter the seed texts.
        self.assertEqual(settings.research_ui_port, 3300)
        texts = config.layer_texts(self.config_dir)
        self.assertNotIn("luntu.port", texts)
        self.assertNotIn("launcher.namespace", texts)
        with self.assertRaisesRegex(config.ConfigError,
                                    r"\[openwebui\] port in the settings database: .*Luntu's Configuration page"):
            config.load(self.config_dir, stored={"openwebui.port": "many"})

    # A sparse local file overrides only its own keys; package defaults fill the rest.
    def test_local_settings_keep_unset_package_defaults(self):
        defaults = self.project / "defaults"
        defaults.mkdir()
        (defaults / config.LUNTU_CONFIG_NAME).write_text("[openwebui]\nport = 3201\nauth = true\n", encoding="utf-8")
        self.path.write_text("[openwebui]\nauth = false\n", encoding="utf-8")
        settings = config.load(defaults, self.config_dir)
        self.assertEqual(settings.port, 3201)
        self.assertFalse(settings.auth)


    # The base image belongs to [images]; a project override wins over packaged defaults.
    def test_terminal_base_image_uses_the_images_section(self):
        defaults = self.project / "defaults"
        defaults.mkdir()
        (defaults / config.LUNTU_CONFIG_NAME).write_text("[images]\nterminal_server_image=upstream:default\nterminal_server_image_hash=\n")
        settings = config.load(defaults, self.config_dir)
        self.assertEqual(settings.compose_variables()["LOAF_TERMINAL_BASE_IMAGE"], "upstream:default")
        with self.path.open("a") as source:
            source.write("[images]\nterminal_server_image=upstream:current\n")
        settings = config.load(defaults, self.config_dir)
        self.assertEqual(settings.compose_variables()["LOAF_TERMINAL_BASE_IMAGE"], "upstream:current")

    # Web search settings map to Compose variables and control the banner.
    def test_web_search_settings_and_environment(self):
        self.path.write_text("[images]\nweb_search_image = searxng/searxng:test\n\n"
                             "[searxng]\nenabled = true\nconfirmation = false\n"
                             "language = en-US\nresult_count = 8\n")
        settings = config.load(self.config_dir)
        self.assertTrue(settings.web_search_enabled)
        self.assertFalse(settings.web_search_confirmation)
        variables = settings.compose_variables()
        self.assertEqual(variables["LOAF_WEB_SEARCH_ENABLE"], "true")
        self.assertEqual(variables["LOAF_WEB_SEARCH_CONFIRMATION"], "false")
        self.assertIn("loaf-web-search-notice", variables["LOAF_WEBUI_BANNERS"])
        self.assertEqual(variables["LOAF_WEB_SEARCH_BASE_IMAGE"],
                         f"searxng/searxng:test@sha256:{config.WEB_SEARCH_IMAGE_HASH}")
        self.assertEqual(variables["LOAF_WEB_SEARCH_LANGUAGE"], "en-US")
        self.assertEqual(variables["LOAF_WEB_SEARCH_RESULT_COUNT"], "8")
        # The default keeps Open WebUI's per-request confirmation and adds no banner.
        self.path.write_text("[searxng]\nenabled = true\n")
        settings = config.load(self.config_dir)
        self.assertTrue(settings.web_search_confirmation)
        self.assertEqual(settings.compose_variables()["LOAF_WEBUI_BANNERS"], "[]")

    # The tag and the digest reach Compose together; an empty hash leaves the bare tag.
    def test_image_tag_and_hash_are_combined_for_compose(self):
        digest = "a" * 64
        self.path.write_text(f"[images]\nollama_image = registry.example/ollama:1\nollama_image_hash = {digest}\n"
                             "ollama_mode = full\nwebui_image_hash =\nswift_mode = cuda-slim\nvllm_image_hash =\n"
                             "openlit_image = registry.example/openlit:2\nopenlit_image_hash =\n")
        variables = config.load(self.config_dir).compose_variables()
        self.assertEqual(variables["LOAF_INI_OLLAMA_IMAGE"], f"registry.example/ollama:1@sha256:{digest}")
        self.assertEqual(variables["LOAF_INI_OLLAMA_MODE"], "full")
        self.assertEqual(variables["LOAF_INI_WEBUI_IMAGE"], config.WEBUI_IMAGE)
        self.assertEqual(variables["LOAF_INI_SWIFT_MODE"], "cuda-slim")
        self.assertEqual(variables["LOAF_INI_VLLM_IMAGE"], config.VLLM_IMAGE)
        self.assertEqual(variables["LOAF_INI_SWIFT_IMAGE"],
                         f"{config.SWIFT_IMAGE}@sha256:{config.SWIFT_IMAGE_HASH}")
        self.assertEqual(variables["LOAF_OPENLIT_BASE_IMAGE"], "registry.example/openlit:2")
        self.assertEqual(variables["LOAF_OPENLIT_CLICKHOUSE_BASE_IMAGE"],
                         f"{config.OPENLIT_CLICKHOUSE_IMAGE}@sha256:{config.OPENLIT_CLICKHOUSE_IMAGE_HASH}")

    # Images refuse spaces and digests; hashes and modes accept only their allowed values.
    def test_image_settings_are_validated(self):
        for source, message in (
            ("[images]\nollama_image = ollama/ollama:1@sha256:" + "a" * 64 + "\n", "ollama_image: .*_image_hash"),
            ("[images]\nswift_image = two words\n", "swift_image: .*without spaces"),
            ("[images]\nwebui_image_hash = " + "A" * 64 + "\n", "webui_image_hash: .*64 lowercase"),
            ("[images]\nterminal_server_image_hash = abc\n", "terminal_server_image_hash: .*64 lowercase"),
            ("[images]\nopenlit_image_hash = sha256:" + "a" * 64 + "\n", "openlit_image_hash"),
            ("[images]\nollama_mode = loaf-ollama-cpu\n", "ollama_mode: expected one of cpu, cuda12, cuda13, full"),
            ("[images]\nvllm_image = vllm@sha256:" + "a" * 64 + "\n", "vllm_image: .*_image_hash"),
            ("[images]\nswift_mode = rocm\n", "swift_mode: expected one of cuda-slim, cuda, cpu"),
            ("[images]\nwebui_mode = full\n", "unknown setting"),
        ):
            with self.subTest(ini=source), self.assertRaisesRegex(config.ConfigError, message):
                self.path.write_text(source)
                config.load(self.config_dir)

    # Language tokens and result counts outside the allowed range fail loudly.
    def test_web_search_settings_are_validated(self):
        for source, message in (
            ("[searxng]\nlanguage = has space\n", "language"),
            ("[searxng]\nresult_count = 0\n", "positive integer"),
            ("[searxng]\nresult_count = 21\n", "1 to 20"),
        ):
            with self.subTest(ini=source), self.assertRaisesRegex(config.ConfigError, message):
                self.path.write_text(source)
                config.load(self.config_dir)

    # Legacy terminal tool-server names are rejected, not silently ignored.
    def test_retired_terminal_settings_are_rejected(self):
        for source, message in (
            ("[tool_server]\nenabled=true\n", r"unknown section \[tool_server\]"),
            ("[terminal-server]\nenabled=true\n", r"unknown section \[terminal-server\]"),
            ("[open_terminal]\nbase_image=upstream:test\n", "unknown setting.*base_image"),
            ("[tests]\nrun_tool_server_tests=true\n", "unknown setting.*run_tool_server_tests"),
        ):
            with self.subTest(ini=source), self.assertRaisesRegex(config.ConfigError, message):
                self.path.write_text(source)
                config.load(self.config_dir)

    # The former backup names are rejected with their replacements.
    def test_retired_backup_settings_are_rejected(self):
        for source, message in (
            ("[transfer]\nexport_dir=old\n", "export_dir has been removed. Use .*backup_dir"),
            ("[transfer]\nbackup_version_min=3\n", "backup_version_min has been removed. Use .*archive_version_min"),
        ):
            with self.subTest(ini=source), self.assertRaisesRegex(config.ConfigError, message):
                self.path.write_text(source)
                config.load(self.config_dir)

    # The network defaults to local and accepts only documented modes.
    def test_terminal_network_defaults_and_validates(self):
        self.assertEqual(config.load(self.config_dir).terminal_server_network, "local")
        for value in ("isolated", "host", "local"):
            with self.subTest(value=value):
                self.path.write_text(f"[open_terminal]\nnetwork = {value}\n")
                self.assertEqual(config.load(self.config_dir).compose_variables()["LOAF_TERMINAL_NETWORK"], value)
        for value in ("internet", "connected"):
            with self.subTest(value=value):
                self.path.write_text(f"[open_terminal]\nnetwork = {value}\n")
                with self.assertRaisesRegex(config.ConfigError, "expected isolated, host or local"):
                    config.load(self.config_dir)

    # APT settings affect builds only when the build is told to include repositories.
    def test_builds_use_the_apt_settings_only_with_apt_repos(self):
        step = cli.Step(("terminal",), ("build", "terminal-server"))
        self.path.write_text("[open_terminal]\nenabled = true\napt_source_file=config/local mirror.sources\n"
                             "apt_repository_dir = mirror\n")
        settings = config.load(self.config_dir)
        # Without --with-apt-repos, a build reads neither setting, so missing files do not matter.
        plain = cli.Compose(self.project, settings=settings).variables(step)
        self.assertFalse([name for name in plain if "_APT_" in name], plain)
        compose = cli.Compose(self.project, settings=settings, build_apt_sources=True)
        self.assertFalse([name for name in compose.variables() if "_APT_" in name])
        with self.assertRaisesRegex(FileNotFoundError, "Terminal server APT source file is missing"):
            compose.variables(step)
        source = self.config_dir / "local mirror.sources"
        source.write_text("Types: deb\nURIs: file:/run/loaf-apt/repository\nSuites: ./\nTrusted: yes\n")
        with self.assertRaisesRegex(FileNotFoundError, "APT repository directory is missing"):
            compose.variables(step)
        repository = self.project / "mirror"
        repository.mkdir()
        (repository / "Packages.xz").write_bytes(b"")
        variables = compose.variables(step)
        # Buildx gets the source's text, not its file, and the repository as a named build context.
        self.assertEqual(variables["LOAF_TERMINAL_BUILD_APT_SOURCE"], source.read_text())
        self.assertEqual(variables["LOAF_TERMINAL_BUILD_APT_SOURCE_FORMAT"], "sources")
        self.assertEqual(variables["LOAF_TERMINAL_BUILD_APT_SOURCE_HASH"], sha256(source.read_bytes()).hexdigest())
        self.assertEqual(variables["LOAF_TERMINAL_BUILD_APT_REPOSITORY_DIR"], str(repository))
        self.assertEqual(variables["LOAF_TERMINAL_BUILD_APT_KEEP_DEFAULT_SOURCES"], "false")
        self.assertNotIn("LOAF_TERMINAL_APT_SOURCE_FILE", variables)
        source.write_text("Types: deb\nURIs: http://modified.test/debian\nSuites: trixie\nComponents: main\n")
        self.assertNotEqual(compose.variables(step)["LOAF_TERMINAL_BUILD_APT_SOURCE_HASH"],
                            variables["LOAF_TERMINAL_BUILD_APT_SOURCE_HASH"])
        self.path.write_text("[open_terminal]\napt_source_file=config/local.txt\n")
        with self.assertRaisesRegex(config.ConfigError, "expected a Debian APT file"):
            config.load(self.config_dir)

    # Every start must apply current APT settings, but stop and build must not.
    def test_every_terminal_start_applies_the_current_apt_settings(self):
        self.path.write_text("[open_terminal]\nenabled = true\napt_source_file = config/offline.sources\n"
                             "apt_repository_dir = mirror\n")
        compose = cli.Compose(self.project, settings=config.load(self.config_dir))
        start = cli.Step(("terminal",), ("up", "--no-build", "--pull", "never", "terminal-server"))
        stop = cli.Step(("terminal",), ("stop", "terminal-server"))
        build = cli.Step(("terminal",), ("build", "terminal-server"))
        overlay = str(cli.assets.DATA_DIR / "compose.terminal-apt-source.yml")
        repository_overlay = str(cli.assets.DATA_DIR / "compose.terminal-apt-repository.yml")
        command = compose.command(start)
        self.assertIn(overlay, command)
        self.assertIn(repository_overlay, command)
        for step in (stop, build):
            self.assertNotIn(overlay, compose.command(step))
            self.assertNotIn(repository_overlay, compose.command(step))
            self.assertFalse([name for name in compose.variables(step) if "_APT_" in name])
        with self.assertRaisesRegex(FileNotFoundError, "APT source file is missing"):
            compose.variables(start)
        source = self.config_dir / "offline.sources"
        source.write_text("Types: deb\nURIs: http://mirror.test/debian\nSuites: trixie\nComponents: main\n")
        with self.assertRaisesRegex(FileNotFoundError, "APT repository directory is missing"):
            compose.variables(start)
        repository = self.project / "mirror"
        repository.mkdir()
        with self.assertRaisesRegex(FileNotFoundError, "has no APT index"):
            compose.variables(start)
        (repository / "Packages.xz").write_bytes(b"")
        before = compose.variables(start)
        self.assertEqual(before["LOAF_TERMINAL_APT_KEEP_DEFAULT_SOURCES"], "false")
        self.assertEqual(before["LOAF_TERMINAL_APT_SOURCE_FILE"], str(source))
        self.assertEqual(before["LOAF_TERMINAL_APT_SOURCE_FORMAT"], "sources")
        self.assertEqual(before["LOAF_TERMINAL_APT_REPOSITORY_DIR"], str(repository))
        self.assertEqual(before["LOAF_TERMINAL_APT_REPOSITORY_SOURCE"],
                         "deb [trusted=yes] file:/run/loaf-apt/repository ./\n")
        generated = Path(before["LOAF_TERMINAL_APT_REPOSITORY_FILE"])
        self.assertFalse(generated.exists())
        self.assertEqual(generated.parent, self.project / "data/install-cache")
        compose.prepare_step(start)
        self.assertEqual(generated.read_text(), before["LOAF_TERMINAL_APT_REPOSITORY_SOURCE"])
        # A changed source changes the terminal server's label, so the next start recreates it.
        source.write_text("Types: deb\nURIs: http://other.test/debian\nSuites: trixie\nComponents: main\n")
        self.assertNotEqual(before["LOAF_TERMINAL_APT_SOURCE_HASH"],
                            compose.variables(start)["LOAF_TERMINAL_APT_SOURCE_HASH"])
        # A source that names the repository itself keeps APT from seeing it twice.
        source.write_text("Types: deb\nURIs: file:/run/loaf-apt/repository\nSuites: ./\nTrusted: yes\n")
        self.assertTrue(compose.repository_source(repository).startswith("#"))
        self.assertNotEqual(compose.prepare_step(start)["LOAF_TERMINAL_APT_REPOSITORY_HASH"],
                            before["LOAF_TERMINAL_APT_REPOSITORY_HASH"])
        self.assertEqual(generated.read_text(), "# apt_source_file names this repository.\n")
        # The repository applies on its own, and the flag can keep the image's APT sources.
        self.path.write_text("[open_terminal]\nenabled = true\napt_repository_dir = mirror\n"
                             "apt_keep_default_sources = true\n")
        alone = cli.Compose(self.project, settings=config.load(self.config_dir))
        self.assertNotIn(overlay, alone.command(start))
        self.assertIn(repository_overlay, alone.command(start))
        self.assertEqual(alone.variables(start)["LOAF_TERMINAL_APT_REPOSITORY_DIR"], str(repository))
        self.assertNotIn("LOAF_TERMINAL_APT_SOURCE_FILE", alone.variables(start))
        self.assertEqual(alone.variables(start)["LOAF_TERMINAL_APT_KEEP_DEFAULT_SOURCES"], "true")
        apt_build = cli.Compose(self.project, settings=alone.settings, build_apt_sources=True)
        self.assertEqual(apt_build.variables(build)["LOAF_TERMINAL_BUILD_APT_KEEP_DEFAULT_SOURCES"], "true")
        # The current provisioner serves even without either APT setting.
        for network in ("isolated", "host", "local"):
            with self.subTest(network=network):
                self.path.write_text(f"[open_terminal]\nenabled = true\nnetwork = {network}\n")
                plain = cli.Compose(self.project, settings=config.load(self.config_dir))
                self.assertNotIn(overlay, plain.command(start))
                self.assertNotIn(repository_overlay, plain.command(start))
                self.assertNotIn("LOAF_TERMINAL_APT_REPOSITORY_FILE", plain.variables(start))

    # Flat and suite-style repositories generate the expected APT sources.
    def test_repository_sources_cover_flat_and_suite_repositories(self):
        compose = cli.Compose(self.project, settings=config.Settings())
        repository = self.project / "mirror"
        trixie = repository / "dists/trixie"
        trixie.mkdir(parents=True)
        (trixie / "InRelease").write_text("-----BEGIN PGP SIGNED MESSAGE-----\nSuite: stable\n"
                                          "Components: main contrib\n")
        local = repository / "dists/local"
        local.mkdir()
        (local / "Release").write_text("Codename: local\nComponents: main\n")
        (repository / "dists/stable").symlink_to("trixie")
        (repository / "dists/broken").mkdir()
        # A signed suite needs the image's keys; an unsigned one is trusted. Links and suites without Release go.
        self.assertEqual(compose.repository_source(repository),
                         "deb [trusted=yes] file:/run/loaf-apt/repository local main\n"
                         "deb file:/run/loaf-apt/repository trixie main contrib\n")
        (repository / "Packages").write_text("")
        self.assertTrue(compose.repository_source(repository).startswith(
            "deb [trusted=yes] file:/run/loaf-apt/repository ./\n"))
        (repository / "Packages").unlink()
        for suite in (trixie, local):
            for name in ("InRelease", "Release"):
                (suite / name).unlink(missing_ok=True)
        with self.assertRaisesRegex(FileNotFoundError, "no APT index"):
            compose.repository_source(repository)

    # Only an enabled deb line pointing at the repository suppresses the generated source.
    @optional("extended")
    def test_only_an_active_repository_uri_overrides_the_generated_source(self):
        repository = self.project / "mirror"
        repository.mkdir()
        (repository / "Packages").touch()
        uri = "file:/run/loaf-apt/repository"
        generated = f"deb [trusted=yes] {uri} ./\n"
        for suffix, content, uses_repository in (
            ("list", f"# deb {uri} ./\n", False),
            ("list", f"deb http://mirror.test/debian trixie main # {uri}\n", False),
            ("list", f"deb-src [trusted=yes] {uri} ./\n", False),
            ("list", "deb [trusted=yes] file:///run/loaf-apt/repository/ ./\n", True),
            ("sources", f"Types: deb\nURIs: {uri}\nSuites: ./\nEnabled: no\n", False),
            ("sources", f"Types: deb\nURIs: {uri}\nSuites: ./\nEnabled: false\n", False),
            ("sources", f"Types: deb-src\nURIs: {uri}\nSuites: ./\nTrusted: yes\n", False),
            ("sources", f"Types:deb\nURIs:{uri}\nSuites:./\nEnabled:\n no\n", False),
            ("sources", "Types: deb\nURIs: http://mirror.test/debian\nSuites: trixie\nComponents: main\n"
                        "Signed-By: /run/loaf-apt/repository/key.gpg\n", False),
            ("sources", f"Types: deb\nURIs: http://mirror.test/debian\n {uri}\nSuites: ./\n", True),
        ):
            with self.subTest(content=content):
                source = self.config_dir / f"mirror.{suffix}"
                source.write_text(content)
                compose = cli.Compose(self.project, settings=config.Settings(terminal_server_apt_source_file=source))
                self.assertEqual(compose.repository_source(repository),
                                 "# apt_source_file names this repository.\n" if uses_repository else generated)

    # Validate the configured source by its extension and required fields.
    def test_an_apt_source_must_match_its_format(self):
        # Parse one named source through the CLI's APT helper.
        def parsed(name):
            settings = config.Settings(terminal_server_apt_source_file=Path("config") / name)
            return cli.Compose(self.project, settings=settings).terminal_apt_source()

        for name, content, message in (
            ("deb822.list", "# mirror\nTypes: deb\nURIs: https://mirror.test/debian\n", "Use .sources"),
            ("one-line.sources", "deb https://mirror.test/debian trixie main\n", "Use .list"),
            ("missing-component.list", "deb https://mirror.test/debian trixie\n", "invalid Debian APT syntax"),
            ("missing-suite.sources", "Types: deb\nURIs: https://mirror.test/debian\n", "invalid Debian APT syntax"),
        ):
            with self.subTest(name=name):
                (self.config_dir / name).write_text(content)
                with self.assertRaisesRegex(config.ConfigError, message):
                    parsed(name)
        for name, content in (("good.list", "deb https://mirror.test/debian trixie main\n"),
                              ("good.sources", "Types: deb\nURIs: https://mirror.test/debian\nSuites: trixie\nComponents: main\n"),
                              ("empty.list", "")):
            (self.config_dir / name).write_text(content)
            self.assertEqual(parsed(name).path, self.config_dir / name)
        mirror = self.config_dir / "mirror"
        mirror.write_text("Types: deb\nURIs: https://mirror.test/debian\nSuites: trixie\nComponents: main\n")
        (self.config_dir / "linked.sources").symlink_to(mirror.name)
        self.assertEqual(parsed("linked.sources").path, mirror)
        (self.config_dir / "bad.list").write_bytes(b"# invalid byte \xff\n")
        with self.assertRaisesRegex(config.ConfigError, "bad.list must be UTF-8"):
            parsed("bad.list")

    # Serving rejects sources that the chosen terminal network cannot reach.
    def test_runtime_apt_sources_follow_the_network_mode(self):
        path = self.config_dir / "mirror.list"
        repo = self.project / "repo"
        repo.mkdir()
        (repo / "Packages").touch()
        for network, uri, mounted, accepts in (
            ("isolated", "http://host.docker.internal:8001/debian", False, False),
            ("isolated", "file:/run/loaf-apt/repository", False, False),
            ("isolated", "file:/run/loaf-apt/repository", True, True),
            ("host", "http://host.docker.internal:8001/debian", False, True),
            ("host", "https://deb.debian.org/debian", True, False),
            ("host", "file:/run/loaf-apt/repository", True, True),
            ("local", "http://mirror.lan/debian", False, True),
        ):
            with self.subTest(network=network, uri=uri, mounted=mounted):
                path.write_text(f"deb {uri} {'./' if uri.startswith('file:') else 'trixie main'}\n")
                settings = config.Settings(terminal_server_apt_source_file=path, terminal_server_network=network,
                                           terminal_server_apt_repository_dir=repo if mounted else None)
                compose = cli.Compose(self.project, settings=settings)
                if accepts:
                    self.assertEqual(compose.terminal_apt_inputs(serving=True)[0].path, path)
                else:
                    with self.assertRaisesRegex(config.ConfigError, f"network = {network} requires"):
                        compose.terminal_apt_inputs(serving=True)
                self.assertEqual(compose.terminal_apt_inputs(serving=False)[0].path, path)

    # Packaged models and defaults fill gaps; local files override them.
    def test_local_model_selection_uses_packaged_files_only_when_missing_locally(self):
        # The running loaf's packaged files: its defaults and model lists.
        data = self.project / "packaged-data"
        defaults = data / "config"
        defaults.mkdir(parents=True)
        (data / "compose.yml").touch()
        packaged = patch.object(cli.assets, "DATA_DIR", data)
        packaged.start()
        self.addCleanup(packaged.stop)
        (defaults / config.LUNTU_CONFIG_NAME).write_text("[launcher]\nwait_timeout = 480\n", encoding="utf-8")
        (defaults / "models.ini").write_text(f"[models.chat.bundled]\nmodel_gguf = hf.co/example/bundled:Q4\nrevision_gguf = {PIN}\n", encoding="utf-8")
        (defaults / "example.ini").write_text(f"[models.chat.example]\nmodel_gguf = hf.co/example/example:Q4\nrevision_gguf = {PIN}\n", encoding="utf-8")
        args = ["--project-dir", str(self.project), "download", "--dry-run"]

        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(args), 0)
        self.assertIn("hf.co/example/bundled", output.getvalue())

        self.path.write_text("[launcher]\nmodels_file = example.ini\n", encoding="utf-8")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(args), 0)
        self.assertIn("hf.co/example/example", output.getvalue())
        self.assertNotIn("hf.co/example/bundled", output.getvalue())

        (self.config_dir / "example.ini").write_text(f"[models.chat.local]\nmodel_gguf = hf.co/example/local:Q4\nrevision_gguf = {PIN}\n", encoding="utf-8")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(args), 0)
        self.assertIn("hf.co/example/local", output.getvalue())
        self.assertNotIn("hf.co/example/example", output.getvalue())

    # CFG-5: the settings database holds every secret, so paths of an installed older layer are ignored.
    def test_former_secret_file_settings_are_ignored(self):
        legacy = self.project / "etc"
        legacy.mkdir()
        (legacy / config.LUNTU_CONFIG_NAME).write_text(
            "[open_terminal]\nsecret_file = /srv/terminal-server.secret\n"
            "[luntu]\naccounts_file = /srv/accounts\n"
            "[openlit]\nsecret_file = /srv/insight-openlit.secret\n", encoding="utf-8")
        self.assertEqual(config.load(legacy), config.Settings())
        self.assertEqual(config.layer_texts(legacy), {})
        for name in ("terminal_server_secret_file", "research_ui_accounts_file", "insight_openlit_secret_file"):
            self.assertFalse(hasattr(config.Settings(), name))

    # edit_text updates keys in place and preserves unrelated comments and order.
    def test_edit_text_changes_single_lines_and_keeps_comments(self):
        text = "# Header\n[launcher]\n# Blank selects loaf.\nnamespace = v1\n\n[open_terminal]\n# enabled = false\n"
        edited = config.edit_text(text, {("launcher", "namespace"): "v2", ("open_terminal", "enabled"): "false",
                                         ("openwebui", "port"): "3100"})
        self.assertEqual(edited, "# Header\n[launcher]\n# Blank selects loaf.\nnamespace = v2\n\n[open_terminal]\n"
                                 "enabled = false\n\n[openwebui]\nport = 3100\n")
        with self.assertRaises(ValueError):
            config.edit_text("", {("launcher", "namespace"): "a\nb"})

    # Invalid INI values must stop the command before any Docker call.
    def test_bad_ini_stops_before_docker(self):
        for ini, error in (
            ("[openwebui]\nport = 65536\n", "port from 1 to 65535"),
            ("[openwebui]\nauth = maybe\n", "expected true or false"),
            ("[ollama]\nstartup_timeout = 0\n", "positive integer"),
            ("[transfer]\ncompression_level = -1\n", "compression level from 0 to 9"),
            ("[online]\nenabled = maybe\n", "expected true or false"),
            ("[online]\nollama_cloud = true\n", "ollama_cloud has been removed"),
            ("[luntu]\nenabled = manual\n", "expected true or false"),
            ("[transfer]\nbackup_version_min = 3\n", "backup_version_min has been removed"),
            ("[openwebui]\nbind_address = example.org\n", "expected an IPv4 or IPv6 address"),
            ("[launcher]\nnamespace = Invalid.1\n", "expected a lowercase Compose name"),
            ("[launcher]\nwait_timeout = -1\n", "expected 0 to wait without a limit"),
            ("[launcher]\ndocker_env_enable = maybe\n", "expected true or false"),
            ("[open_terminal]\ncommand_wait_seconds = 241\n", "expected 0 to return at once or at most 240 seconds"),
            ("[open_terminal]\ncommand_wait_seconds = -1\n", "expected 0 to return at once or at most 240 seconds"),
            ("[openwebui]\nprt = 3030\n", "unknown setting"),
            ("[web]\nport = 3030\n", "unknown section"),
            ("[openwebui]\nport = 3030\nport = 3031\n", "already exists"),
        ):
            with self.subTest(ini=ini):
                self.path.write_text("", encoding="utf-8")
                self.cli_path.write_text("", encoding="utf-8")
                target = self.cli_path if "[launcher]\nnamespace" in ini else self.path
                target.write_text(ini, encoding="utf-8")
                with (
                    patch("loaf.cli.subprocess.run") as run,
                    redirect_stderr(io.StringIO()) as diagnostics,
                    self.assertRaises(SystemExit) as result,
                ):
                    cli.main(["--project-dir", str(self.project), "run", "offline"])
                run.assert_not_called()
                self.assertEqual(result.exception.code, 2)
                self.assertIn(target.name, diagnostics.getvalue())
                self.assertIn(error, diagnostics.getvalue())

    # Configured model file and timeout apply, but command-line flags override them.
    def test_configured_deployment_model_file_and_timeout_can_be_overridden(self):
        self.cli_path.write_text("[launcher]\nnamespace = v2\n", encoding="utf-8")
        self.path.write_text(
            "[launcher]\nmodels_file = model list.ini\nwait_timeout = 420\n",
            encoding="utf-8",
        )
        (self.config_dir / "models.ini").write_text(f"[models.chat.default]\nmodel_gguf = hf.co/example/default:Q4\nrevision_gguf = {PIN}\n", encoding="utf-8")
        (self.config_dir / "model list.ini").write_text(f"[models.chat.custom]\nmodel_gguf = hf.co/example/configured:Q4\nrevision_gguf = {PIN}\n", encoding="utf-8")
        override = self.project / "override.ini"
        override.write_text(f"[models.chat.override]\nmodel_gguf = hf.co/example/override:Q4\nrevision_gguf = {PIN}\n", encoding="utf-8")
        args = ["--project-dir", str(self.project), "download", "--dry-run"]
        with patch("loaf.cli.subprocess.run") as run, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(args), 0)
        plan = output.getvalue()
        for value in ("(loaf-v2)", "hf.co/example/configured"):
            self.assertIn(value, plan)
        self.assertNotIn("hf.co/example/default", plan)
        with patch("loaf.cli.subprocess.run") as override_run, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main([*args, "--namespace=", "--models-file", str(override)]), 0)
        plan = output.getvalue()
        for value in ("(loaf)", "hf.co/example/override"):
            self.assertIn(value, plan)
        self.assertNotIn("loaf-v2", plan)
        self.assertNotIn("hf.co/example/configured", plan)
        self.assertNotIn("hf.co/example/default", plan)
        self.assertFalse((self.project / "data/.run.lock").exists())
        run.assert_not_called()
        override_run.assert_not_called()

    # Serving forwards every WebUI setting under its LOAF_WEBUI_ prefix.
    def test_serving_applies_webui_settings(self):
        self.path.write_text(
            "[openwebui]\nbind_address = ::1\nport = 3100\nauth = false\n"
            "api_keys_enable = false\nmcpo_tools = none\n"
            "subagents = false\nsubagents_max_concurrent = 3\n"
            "subagents_max_background = 2\ncode_execution = false\n"
            "image_generation = true\nimage_prompt_generation = false\nvideo_generation = true\n"
            "video_timeout = 600\nvideo_poll_interval = 2.5\ndisable_startup_config_sync = true\n",
            encoding="utf-8",
        )
        settings = config.load(self.config_dir)
        self.assertEqual(settings.webui_url(), "http://[::1]:3100")
        env = settings.compose_variables()
        self.assertEqual(env["LOAF_WEBUI_BIND_ADDRESS"], "::1")
        self.assertEqual(env["LOAF_WEBUI_PORT"], "3100")
        self.assertEqual(env["LOAF_WEBUI_AUTH"], "false")
        for key, value in {
            "API_KEYS_ENABLE": "false", "MCPO_TOOLS": "none",
            "SUBAGENTS": "false", "SUBAGENTS_MAX_CONCURRENT": "3",
            "SUBAGENTS_MAX_BACKGROUND": "2", "CODE_EXECUTION": "false",
            "IMAGE_GENERATION": "true", "IMAGE_PROMPT_GENERATION": "false", "VIDEO_GENERATION": "true",
            "VIDEO_TIMEOUT": "600", "VIDEO_POLL_INTERVAL": "2.5", "DISABLE_STARTUP_CONFIG_SYNC": "true",
        }.items():
            with self.subTest(key=key):
                self.assertEqual(env[f"LOAF_WEBUI_{key}"], value)

    # Out-of-range booleans, counts and durations fail configuration loading.
    def test_invalid_webui_limits_and_media_settings_are_rejected(self):
        for line in (
            "api_keys_enable = sometimes", "mcpo_tools = some",
            "subagents_max_concurrent = 0", "subagents_max_background = -1", "image_generation = sometimes",
            "image_prompt_generation = maybe", "video_timeout = 0", "video_poll_interval = nan",
        ):
            with self.subTest(line=line):
                self.path.write_text(f"[openwebui]\n{line}\n", encoding="utf-8")
                with self.assertRaisesRegex(config.ConfigError, line.split()[0]):
                    config.load(self.path.parent)

    # The [tests] settings reach the tests as environment variables, and exported ones take precedence. The switches of
    # earlier releases are gone: parts of loaf test select the optional tests.
    def test_verification_environment_carries_the_test_settings(self):
        self.cli_path.write_text(
            "[launcher]\nnamespace = v2\n[tests]\nallow_legacy_terminal_bridge = true\nuse_memory_tmp = true\n",
            encoding="utf-8",
        )
        (self.project / "python-package/tests").mkdir(parents=True)
        env = {key: value for key, value in os.environ.items() if key not in (
            "ALLOW_LEGACY_TERMINAL_BRIDGE", "USE_MEMORY_TMP")}
        env["USE_MEMORY_TMP"] = "0"
        with (
            patch.dict(os.environ, env, clear=True),
            patch("loaf.cli.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run,
        ):
            self.assertEqual(cli.main(["--project-dir", str(self.project), "test"]), 0)
        child_env = run.call_args.kwargs["env"]
        self.assertEqual(child_env["ALLOW_LEGACY_TERMINAL_BRIDGE"], "1")
        self.assertEqual(child_env["USE_MEMORY_TMP"], "0")
        self.assertFalse({name for name in child_env if name.startswith("RUN_") and name.endswith("_TESTS")} - set(env))
        for setting in ("run_docker_tests", "run_research_tests"):
            with self.subTest(setting=setting):
                self.cli_path.write_text(f"[tests]\n{setting} = true\n", encoding="utf-8")
                with self.assertRaisesRegex(config.ConfigError, f"unknown setting.*{setting}"):
                    config.load(self.cli_path.parent)


# CFG-1, CFG-8, CTL-8: settings come from the Luntu backend or the internal seed, never a host-side mirror.
class ConfigCommandTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf config ")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        self.config_dir = self.project / "config"
        self.config_dir.mkdir()
        self.config_dir.joinpath(config.LUNTU_CONFIG_NAME).write_text(
            "[openwebui]\nport = 3300\n[online]\nenabled = false\n", encoding="utf-8")
        self.config_dir.joinpath(config.CLI_CONFIG_NAME).write_text(
            "[launcher]\nnamespace = demo\n", encoding="utf-8")
        self.layers = (assets.config_dir(), self.config_dir)
        self.settings = config.load(*self.layers)
        self.scope = cli.Scope(self.project, self.config_dir, None, self.layers, self.settings,
                               "loaf-demo", "demo", False)
        self.compose = cli.Compose(self.project, settings=self.settings)
        self.args = SimpleNamespace()
        clear = patch.object(cli.luntu, "clear_settings_cache")
        clear.start()
        self.addCleanup(clear.stop)

    def test_list_names_the_seed_and_cli_files_when_no_database_exists(self):
        stale = self.project / ".loaf-settings.ini"
        stale.write_text("[openwebui]\nport = 3400\n", encoding="utf-8")
        with patch.object(cli.luntu, "stored_settings", return_value=None), \
                redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.config_command(self.args, self.scope, self.compose, ["list"], timeout=300), 0)
        text = output.getvalue()
        lines = text.splitlines()
        self.assertEqual(lines[0], cli.runtime_environment())
        self.assertTrue(lines[0].startswith(f"loaf {assets.release_version()}"))
        self.assertTrue(any(channel in lines[0] for channel in ("source checkout", "standalone", "Debian package")),
                        lines[0])
        indent = " " * len("Settings source: ")
        self.assertEqual(lines[1], "Settings source: packaged defaults")
        self.assertIn(indent + str(self.config_dir / config.LUNTU_CONFIG_NAME), lines)
        self.assertIn(indent + str(self.config_dir / config.CLI_CONFIG_NAME), lines)
        blank = lines.index("")
        self.assertGreater(blank, 3)
        self.assertIn(" = ", lines[blank + 1])
        self.assertIn("openwebui.port = 3300", text)
        self.assertNotIn("openwebui.port = 3400", text)
        self.assertFalse((self.project / "config/config.local.ini").exists())
        self.assertFalse((self.project / "config/config.local.ui").exists())

    def test_list_names_the_database_source_when_it_exists(self):
        stored = {"openwebui.port": "3400", "online.enabled": "false"}
        with patch.object(cli.luntu, "stored_settings", return_value=stored), \
                redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.config_command(self.args, self.scope, self.compose, ["list"], timeout=300), 0)
        text = output.getvalue()
        lines = text.splitlines()
        self.assertEqual(lines[1], "Settings source: the Luntu settings database (volume loaf-demo-luntu)")
        self.assertEqual(lines[2], "")
        self.assertIn("openwebui.port = 3400", text)
        self.assertNotIn("openwebui.port = 3300", text)

    # The image pins that an earlier release's first start stored (pins.py).
    OLD_SWIFT = {"images.swift_image": "python:3.12-slim-bookworm", "images.swift_image_hash": "1a" * 32}

    def pinned(self, facts=None, stored=None):
        return (patch.object(cli.luntu, "stored_settings", return_value=self.OLD_SWIFT if stored is None else stored),
                patch.object(cli.luntu, "pin_facts", return_value=facts or {}))

    def test_list_names_the_image_pins_that_differ(self):
        shipped = cli.pins.shipped_texts(False)
        for facts, state in (({}, "(new pin)"), ({"pins_chosen": '["swift_image"]'}, "(your pin)")):
            stored, chosen = self.pinned(facts)
            with self.subTest(state=state), stored, chosen, redirect_stdout(io.StringIO()) as output:
                cli.config_command(self.args, self.scope, self.compose, ["list"], timeout=300)
            text = output.getvalue()
            self.assertIn(f"Image pins that differ from loaf {assets.release_version()}:", text)
            self.assertIn(f"  images.swift_image = python:3.12-slim-bookworm@sha256:{'1a' * 32}  ships "
                          f"{shipped['images.swift_image']}@sha256:{shipped['images.swift_image_hash']}  {state}", text)
            self.assertIn("Adopt or keep them on Luntu's Images page.", text)
        stored, chosen = self.pinned(stored={"openwebui.port": "3400"})
        with stored, chosen, redirect_stdout(io.StringIO()) as output:
            cli.config_command(self.args, self.scope, self.compose, ["list"], timeout=300)
        self.assertNotIn("Image pins", output.getvalue())

    def test_status_names_only_offered_pins(self):
        args = SimpleNamespace(dry_run=False, cpu=True, attach=False, mode="status")
        for facts, shown in (({}, True), ({"pins_chosen": '["swift_image"]'}, False)):
            stored, chosen = self.pinned(facts)
            with self.subTest(shown=shown), stored, chosen, patch.object(cli, "report_settings"), \
                    patch.object(cli.readiness, "check", return_value=True), redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli.status_command(args, self.scope, compose=self.compose, steps=[]), 0)
            line = f"Image pins  1 new in loaf {assets.release_version()}, not adopted: MS-SWIFT worker (Luntu > Images)"
            self.assertEqual(line in output.getvalue().splitlines(), shown)

    def test_build_names_the_new_pin_and_refuses_a_worker_base_of_another_python(self):
        args = SimpleNamespace(dry_run=True, with_apt_repos=False, mode="build", no_cache=False)
        stored, chosen = self.pinned()
        old = config.Settings(**{**vars(self.settings), "swift_image": "python:3.12-slim-bookworm", "swift_mode": "cpu"})
        scope = cli.Scope(self.project, self.config_dir, None, self.layers, old, "loaf-demo", "demo", False)
        with stored, chosen, patch.object(cli, "execute_plan") as executed, patch.object(cli.subprocess, "run") as run, \
                redirect_stdout(io.StringIO()) as output, \
                self.assertRaisesRegex(config.ConfigError, r"cannot build on python:3.12-slim-bookworm \(\[images\] "
                                                           r"swift_image\): its packaged hash locks are CPython 3.14"):
            cli.build_command(args, scope, self.compose, ["swift"])
        executed.assert_not_called()
        run.assert_not_called()
        self.assertIn("Note: MS-SWIFT worker builds on python:3.12-slim-bookworm ([images] swift_image), not on "
                      f"{cli.pins.shipped_texts(False)['images.swift_image']} that loaf", output.getvalue())
        # The cuda variant builds on the vLLM image, whose Python loaf does not know.
        cuda = cli.Scope(self.project, self.config_dir, None, self.layers, config.Settings(
            **{**vars(old), "swift_mode": "cuda"}), "loaf-demo", "demo", False)
        stored, chosen = self.pinned()
        with stored, chosen, patch.object(cli, "execute_plan") as executed, redirect_stdout(io.StringIO()):
            self.assertEqual(cli.build_command(args, cuda, self.compose, ["swift"]), 0)
        executed.assert_called_once()

    def test_config_only_lists_and_rejects_editing(self):
        for operands in (["set", "openwebui.port=3300"], ["apply"], ["ui-2-cli"], ["cli-2-ui"], ["list", "extra"]):
            with self.subTest(operands=operands), redirect_stdout(io.StringIO()), \
                    self.assertRaisesRegex(config.ConfigError, "Only 'loaf config list', 'export FILE' and 'import FILE'"):
                cli.config_command(self.args, self.scope, self.compose, operands, timeout=300)

    def test_cli_refuses_removed_config_commands_and_options(self):
        for command in (["config", "set", "openwebui.port=3300"], ["config", "apply"], ["config", "ui-2-cli"],
                        ["config", "cli-2-ui"], ["config", "list", "--save-only"]):
            with self.subTest(command=command), patch("loaf.cli.subprocess.run") as run, \
                    redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit) as raised:
                cli.main(["--project-dir", str(self.project), *command])
            self.assertEqual(raised.exception.code, 2)
            self.assertTrue(errors.getvalue())
            run.assert_not_called()


# --- CFG-1, CFG-8: the packaged luntu.ini seed and cli.ini bootstrap split ---
class PackagedDefaultsTests(unittest.TestCase):
    def folder(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf local ")
        self.addCleanup(folder.cleanup)
        return Path(folder.name).resolve()

    # A layer holding both packaged default files.
    def packaged(self):
        directory = self.folder()
        for name in (config.LUNTU_CONFIG_NAME, config.CLI_CONFIG_NAME):
            shutil.copy(TESTS_DIR / "fixtures/defaults" / name, directory / name)
        return directory

    # The packaged luntu.ini fixture holds exactly the built-in default of every database setting.
    def test_the_packaged_luntu_ini_equals_the_built_in_defaults(self):
        path = TESTS_DIR / "fixtures/defaults" / config.LUNTU_CONFIG_NAME
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(path, encoding="utf-8")
        listed = {(section, key) for section in parser.sections() for key in parser[section]}
        known = {(section, key) for section, keys in config.SECTIONS.items() for key in keys
                 if config.in_database(f"{section}.{key}")}
        self.assertEqual(listed, known)
        defaults = config.Settings()
        self.assertEqual(config.load(self.packaged()), defaults)
        for section, key in sorted(known):
            name = config.FIELD_NAMES.get((section, key), key)
            with self.subTest(setting=f"[{section}] {key}"):
                self.assertEqual(config.SECTIONS[section][key](parser[section][key]), getattr(defaults, name))

    # The packaged cli.ini fixture holds exactly the file-only settings, in the cli.ini layer.
    def test_the_packaged_cli_ini_holds_the_file_only_defaults(self):
        path = TESTS_DIR / "fixtures/defaults" / config.CLI_CONFIG_NAME
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(path, encoding="utf-8")
        listed = {(section, key) for section in parser.sections() for key in parser[section]}
        known = {(section, key) for section, keys in config.SECTIONS.items() for key in keys
                 if not config.in_database(f"{section}.{key}")}
        self.assertEqual(listed, known)
        defaults = config.Settings()
        self.assertEqual(config.load(self.packaged()), defaults)
        for section, key in sorted(known):
            name = config.FIELD_NAMES.get((section, key), key)
            with self.subTest(setting=f"[{section}] {key}"):
                value = config.SECTIONS[section][key](parser[section][key])
                self.assertEqual(value, getattr(defaults, name))

    # The two files merge in a layer; the seed text contains only luntu.ini database settings.
    def test_the_split_files_merge_and_only_luntu_ini_seeds_the_database(self):
        project = self.folder()
        (project / config.CLI_CONFIG_NAME).write_text(
            "[launcher]\nnamespace = demo\n[luntu]\nport = 3300\n"
            "[package]\ncode_signature_fail_allow = true\n", encoding="utf-8")
        (project / config.LUNTU_CONFIG_NAME).write_text(
            "[openwebui]\nport = 3100\nauth = false\n[mcpo]\nenabled = true\n", encoding="utf-8")
        settings = config.load(project)
        self.assertEqual((settings.namespace_name, settings.research_ui_port,
                          settings.package_code_signature_fail_allow,
                          settings.port, settings.auth, settings.mcpo_enabled),
                         ("demo", 3300, True, 3100, False, True))
        self.assertEqual(config.layer_texts(project),
                         {"openwebui.port": "3100", "openwebui.auth": "false", "mcpo.enabled": "true"})

        # A later seed layer wins; the removed override files are ignored.
        upper = self.folder()
        (upper / config.LUNTU_CONFIG_NAME).write_text("[openwebui]\nport = 3300\n", encoding="utf-8")
        (upper / config.CLI_CONFIG_NAME).write_text("[luntu]\nport = 3400\n", encoding="utf-8")
        self.assertEqual((config.load(project, upper).port, config.load(project, upper).research_ui_port),
                         (3300, 3400))
        (project / "config.ini").write_text("[openwebui]\nport = 8888\n", encoding="utf-8")
        (project / "config.local.ini").write_text("[openwebui]\nport = 9999\n", encoding="utf-8")
        self.assertEqual(config.load(project).port, 3100)

    # An error names the split file that holds it.
    def test_errors_in_each_split_file_name_it(self):
        project = self.folder()
        for name, text, message in (
            (config.LUNTU_CONFIG_NAME, "[openwebui]\nport = many\n", "port"),
            (config.LUNTU_CONFIG_NAME, "[openwebui]\nnope = 1\n", "unknown setting"),
            (config.LUNTU_CONFIG_NAME, "[nope]\nport = 1\n", "unknown section"),
            (config.LUNTU_CONFIG_NAME, "[webui\n", ""),
            (config.CLI_CONFIG_NAME, "[luntu]\nport = 70000\n", "port"),
            (config.CLI_CONFIG_NAME, "[package]\nunknown = 1\n", "unknown setting"),
            (config.CLI_CONFIG_NAME, "[launcher]\nnamespace = Bad.Name\n", "lowercase Compose name"),
        ):
            with self.subTest(name=name, text=text):
                (project / config.LUNTU_CONFIG_NAME).unlink(missing_ok=True)
                (project / config.CLI_CONFIG_NAME).unlink(missing_ok=True)
                target = project / name
                target.write_text(text, encoding="utf-8")
                with self.assertRaises(config.ConfigError) as caught:
                    config.load(project)
                self.assertIn(str(target), str(caught.exception))
                self.assertIn(message, str(caught.exception))

    # Only the project's cli.ini can move or skip the system layer.
    # The old system-layer selector is retired now that settings use the highest present layer.
    def test_system_config_is_retired(self):
        project = self.folder()
        (project / config.CLI_CONFIG_NAME).write_text("[launcher]\nsystem_config = /srv/other\n", encoding="utf-8")
        with self.assertRaisesRegex(config.ConfigError, "system_config has been removed"):
            config.load(project)

# The host reads the settings database through the read-only Luntu backend, never through a host mirror.
class StoreBackendReadTests(unittest.TestCase):
    def test_read_only_probe_does_not_create_a_database(self):
        from loaf import store
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "loaf.db"
            self.assertFalse(store.exists(path))
            self.assertIsNone(store.stored(path))
            self.assertFalse(path.exists())
            database = store.Store(path)
            try:
                database.save({"openwebui.port": "3210"})
            finally:
                database.close()
            self.assertTrue(store.exists(path))
            self.assertEqual(store.stored(path), {"openwebui.port": "3210"})

    def test_missing_docker_cli_means_no_database(self):
        from loaf import luntu
        folder = tempfile.TemporaryDirectory(prefix="loaf no docker ")
        self.addCleanup(folder.cleanup)
        project = Path(folder.name).resolve()
        luntu.clear_settings_cache(project, "probe")
        self.addCleanup(luntu.clear_settings_cache)
        with patch.object(luntu.subprocess, "run", side_effect=FileNotFoundError("docker")):
            self.assertFalse(luntu.volume_exists(project, "probe"))
            self.assertFalse(luntu.image_exists("probe", project))
            self.assertIsNone(luntu.stored_settings(project, "probe"))
            self.assertFalse(luntu.has_store(project, "probe"))

    def test_stored_settings_falls_back_for_an_older_luntu_image(self):
        from loaf import luntu
        folder = tempfile.TemporaryDirectory(prefix="loaf old backend ")
        self.addCleanup(folder.cleanup)
        project = Path(folder.name).resolve()
        luntu.clear_settings_cache(project, "probe")
        self.addCleanup(luntu.clear_settings_cache)
        with patch.object(luntu, "volume_exists", return_value=True), \
                patch.object(luntu, "remote") as remote:
            current, reader, older = MagicMock(), MagicMock(), MagicMock()
            current.probe.side_effect = luntu.store.StoreError("unknown method")
            reader.stored.side_effect = luntu.store.StoreError("unknown method")
            older.settings.return_value = {"webui.port": "3210"}
            remote.side_effect = [current, reader, older]
            self.assertEqual(luntu.stored_settings(project, "probe"), {"webui.port": "3210"})
            self.assertEqual(remote.call_args_list, [call(project, "probe", readonly=True),
                                                     call(project, "probe", readonly=True), call(project, "probe")])
            # An image without the probe has no facts about image pins.
            self.assertEqual(luntu.pin_facts(project, "probe"), {})
        luntu.clear_settings_cache(project, "probe")
        with patch.object(luntu, "volume_exists", return_value=True), \
                patch.object(luntu, "remote") as remote:
            remote.return_value.probe.side_effect = luntu.store.StoreError("unknown method")
            remote.return_value.stored.return_value = {"webui.port": "3211"}
            self.assertEqual(luntu.stored_settings(project, "probe"), {"webui.port": "3211"})

    def test_stored_settings_uses_the_read_only_backend_and_missing_volume_is_none(self):
        from loaf import luntu
        folder = tempfile.TemporaryDirectory(prefix="loaf store read ")
        self.addCleanup(folder.cleanup)
        project = Path(folder.name).resolve()
        luntu.clear_settings_cache(project, "probe")
        self.addCleanup(luntu.clear_settings_cache)
        with patch.object(luntu, "volume_exists", return_value=False), \
                patch.object(luntu, "remote") as remote:
            self.assertIsNone(luntu.stored_settings(project, "probe"))
            remote.assert_not_called()
        luntu.clear_settings_cache(project, "probe")
        with patch.object(luntu, "volume_exists", return_value=True), \
                patch.object(luntu, "remote") as remote:
            remote.return_value.probe.return_value = {"settings": {"openwebui.port": "3210"},
                                                      "facts": {"pins_chosen": "[\"swift_image\"]"}}
            self.assertEqual(luntu.stored_settings(project, "probe"), {"openwebui.port": "3210"})
            self.assertEqual(luntu.pin_facts(project, "probe"), {"pins_chosen": "[\"swift_image\"]"})
            remote.assert_called_once_with(project, "probe", readonly=True)
            self.assertTrue(luntu.has_store(project, "probe"))
        luntu.clear_settings_cache(project, "probe")
        self.assertNotIn((str(project), "probe"), luntu._PIN_FACTS_CACHE)


class FormerExportListTests(unittest.TestCase):
    """The export lists of a settings database from before v0.17 go on as [transfer] default_export."""

    LISTS = {"transfer.default_volumes_included": "models, models-research, research-datasets, chats, terminals, tools, "
                                                  "models-training, luntu, telemetry",
             "transfer.default_optional_parts": "source, config, installers",
             "transfer.default_images_included": "ollama, open-webui"}

    def test_the_lists_become_the_types_that_they_named(self):
        self.assertEqual(config.load(stored=self.LISTS).default_export, ("backup",))
        chosen = {**self.LISTS, "transfer.default_volumes_included": "luntu, research-datasets",
                  "transfer.default_optional_parts": "", "transfer.default_images_included": ""}
        self.assertEqual(config.load(stored=chosen).default_export, ("datasets-hub", "datasets-own", "accounts", "projects"))
        self.assertEqual(config.load(stored={**chosen, "transfer.default_export": "local"}).default_export, ("local",))
        self.assertEqual(config.load(stored={"transfer.archive_version_min": "5"}).archive_version_min, config.ARCHIVE_VERSION)
