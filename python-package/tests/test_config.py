"""Project INI validation and launcher precedence without Docker."""

import configparser
from contextlib import redirect_stderr, redirect_stdout
import dataclasses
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
from unittest.mock import patch

from loaf import assets, cli, config, setup
from tests import ROOT, StockDefaultsTestCase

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
        self.path = self.config_dir / "config.ini"
        self.path.touch()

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

    # Checkout packages must ship the same defaults as the working config.
    def test_checkout_config_supplies_the_packaged_defaults(self):
        for filename in ("config.ini", "models.ini", "mcpo.json"):
            with self.subTest(filename=filename):
                bundled = assets.DATA_DIR / "config" / filename
                source = ROOT / "config" / filename
                if bundled.is_symlink():
                    self.assertEqual(bundled.resolve(), source)
                else:
                    self.assertEqual(bundled.read_bytes(), source.read_bytes())

    # The default signing key URL names the running release explicitly, since each release has its own key.
    def test_signing_key_url_names_the_current_release(self):
        version = assets.release_version().partition("+")[0]
        self.assertEqual(config.SIGNING_KEY_URL,
                         f"https://github.com/lfech/local-ai-ferry/releases/download/v{version}/loaf-signing-key.pem")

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
                self.assertEqual(re.findall(pattern, path.read_text(encoding="utf-8")), [expected])

    # Paths, booleans and integers are read literally, without shell expansion.
    def test_ini_reads_literal_paths_and_typed_values(self):
        self.path.write_text(
            "[launcher]\nmodels_file = lists/%demo $new.ini\nwait_timeout = 450\ndocker_env_enable = yes\n"
            "[webui]\nbind_address = ::1\nport = 3100\n"
            "[online]\nenabled = yes\n"
            "[transfer]\ncompression_level = 0\n"
            "[terminal_server]\ncommand_wait_seconds = 0\n",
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
        self.path.write_text("[launcher]\nnamespace = files\nmodels_file = files.ini\n"
                             "[webui]\nport = 3100\n[research.ui]\nport = 3300\n")
        stored = {"launcher.namespace": "database", "launcher.models_file": "stored.ini", "webui.port": "3200",
                  "research.ui.port": "3400", "unknown.setting": "x", "webui.retired": "x"}
        settings = config.load(self.config_dir, stored=stored)
        self.assertEqual(settings.namespace_name, "files")
        self.assertEqual(settings.models_file, Path("stored.ini"))
        self.assertEqual(settings.port, 3200)
        # File-only settings stay on their file values (CFG-8).
        self.assertEqual(settings.research_ui_port, 3300)
        self.assertNotIn("research.ui.port", config.layer_texts(self.config_dir))
        with self.assertRaisesRegex(config.ConfigError, r"\[webui\] port in the settings database"):
            config.load(self.config_dir, stored={"webui.port": "many"})

    # A sparse local file overrides only its own keys; package defaults fill the rest.
    def test_local_settings_keep_unset_package_defaults(self):
        defaults = self.project / "defaults"
        defaults.mkdir()
        (defaults / "config.ini").write_text("[webui]\nport = 3201\nauth = true\n", encoding="utf-8")
        self.path.write_text("[webui]\nauth = false\n", encoding="utf-8")
        settings = config.load(defaults, self.config_dir)
        self.assertEqual(settings.port, 3201)
        self.assertFalse(settings.auth)


    # The base image belongs to [images]; a project override wins over packaged defaults.
    def test_terminal_base_image_uses_the_images_section(self):
        defaults = self.project / "defaults"
        defaults.mkdir()
        (defaults / "config.ini").write_text("[images]\nterminal_server_image=upstream:default\nterminal_server_image_hash=\n")
        settings = config.load(defaults, self.config_dir)
        self.assertEqual(settings.compose_variables()["LOAF_TERMINAL_BASE_IMAGE"], "upstream:default")
        with self.path.open("a") as source:
            source.write("[images]\nterminal_server_image=upstream:current\n")
        settings = config.load(defaults, self.config_dir)
        self.assertEqual(settings.compose_variables()["LOAF_TERMINAL_BASE_IMAGE"], "upstream:current")

    # Web search settings map to Compose variables and control the banner.
    def test_web_search_settings_and_environment(self):
        self.path.write_text("[images]\nweb_search_image = searxng/searxng:test\n\n"
                             "[web_search]\nenabled = true\nconfirmation = false\n"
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
        self.path.write_text("[web_search]\nenabled = true\n")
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
            ("[images]\nswift_mode = rocm\n", "swift_mode: expected one of cuda, cuda-slim, cpu"),
            ("[images]\nwebui_mode = full\n", "unknown setting"),
        ):
            with self.subTest(ini=source), self.assertRaisesRegex(config.ConfigError, message):
                self.path.write_text(source)
                config.load(self.config_dir)

    # Language tokens and result counts outside the allowed range fail loudly.
    def test_web_search_settings_are_validated(self):
        for source, message in (
            ("[web_search]\nlanguage = has space\n", "language"),
            ("[web_search]\nresult_count = 0\n", "positive integer"),
            ("[web_search]\nresult_count = 21\n", "1 to 20"),
        ):
            with self.subTest(ini=source), self.assertRaisesRegex(config.ConfigError, message):
                self.path.write_text(source)
                config.load(self.config_dir)

    # Legacy terminal tool-server names are rejected, not silently ignored.
    def test_retired_terminal_settings_are_rejected(self):
        for source, message in (
            ("[tool_server]\nenabled=true\n", r"unknown section \[tool_server\]"),
            ("[terminal-server]\nenabled=true\n", r"unknown section \[terminal-server\]"),
            ("[terminal_server]\nbase_image=upstream:test\n", "unknown setting.*base_image"),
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
                self.path.write_text(f"[terminal_server]\nnetwork = {value}\n")
                self.assertEqual(config.load(self.config_dir).compose_variables()["LOAF_TERMINAL_NETWORK"], value)
        for value in ("internet", "connected"):
            with self.subTest(value=value):
                self.path.write_text(f"[terminal_server]\nnetwork = {value}\n")
                with self.assertRaisesRegex(config.ConfigError, "expected isolated, host or local"):
                    config.load(self.config_dir)

    # APT settings affect builds only when the build is told to include repositories.
    def test_builds_use_the_apt_settings_only_with_apt_repos(self):
        step = cli.Step(("terminal",), ("build", "terminal-server"))
        self.path.write_text("[terminal_server]\nenabled = true\napt_source_file=config/local mirror.sources\n"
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
        self.path.write_text("[terminal_server]\napt_source_file=config/local.txt\n")
        with self.assertRaisesRegex(config.ConfigError, "expected a Debian APT file"):
            config.load(self.config_dir)

    # Every start must apply current APT settings, but stop and build must not.
    def test_every_terminal_start_applies_the_current_apt_settings(self):
        self.path.write_text("[terminal_server]\nenabled = true\napt_source_file = config/offline.sources\n"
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
        self.assertEqual(generated.parent, self.project / "dist/install-cache")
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
        self.path.write_text("[terminal_server]\nenabled = true\napt_repository_dir = mirror\n"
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
                self.path.write_text(f"[terminal_server]\nenabled = true\nnetwork = {network}\n")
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
        (defaults / "config.ini").write_text("[launcher]\nwait_timeout = 480\n", encoding="utf-8")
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
        (legacy / "config.ini").write_text(
            "[terminal_server]\nsecret_file = /srv/terminal-server.secret\n"
            "[research.ui]\naccounts_file = /srv/accounts\n"
            "[insight.openlit]\nsecret_file = /srv/insight-openlit.secret\n", encoding="utf-8")
        self.assertEqual(config.load(legacy), config.Settings())
        self.assertEqual(config.layer_texts(legacy), {})
        for name in ("terminal_server_secret_file", "research_ui_accounts_file", "insight_openlit_secret_file"):
            self.assertFalse(hasattr(config.Settings(), name))

    # edit_text updates keys in place and preserves unrelated comments and order.
    def test_edit_text_changes_single_lines_and_keeps_comments(self):
        text = "# Header\n[launcher]\n# Blank selects loaf.\nnamespace = v1\n\n[terminal_server]\n# enabled = false\n"
        edited = config.edit_text(text, {("launcher", "namespace"): "v2", ("terminal_server", "enabled"): "false",
                                         ("webui", "port"): "3100"})
        self.assertEqual(edited, "# Header\n[launcher]\n# Blank selects loaf.\nnamespace = v2\n\n[terminal_server]\n"
                                 "enabled = false\n\n[webui]\nport = 3100\n")
        with self.assertRaises(ValueError):
            config.edit_text("", {("launcher", "namespace"): "a\nb"})

    # Invalid INI values must stop the command before any Docker call.
    def test_bad_ini_stops_before_docker(self):
        for ini, error in (
            ("[webui]\nport = 65536\n", "port from 1 to 65535"),
            ("[webui]\nauth = maybe\n", "expected true or false"),
            ("[ollama]\nstartup_timeout = 0\n", "positive integer"),
            ("[transfer]\ncompression_level = -1\n", "compression level from 0 to 9"),
            ("[online]\nenabled = maybe\n", "expected true or false"),
            ("[online]\nollama_cloud = true\n", "ollama_cloud has been removed"),
            ("[research.ui]\nenabled = manual\n", "enabled has been removed"),
            ("[transfer]\nbackup_version_min = 3\n", "backup_version_min has been removed"),
            ("[webui]\nbind_address = example.org\n", "expected an IPv4 or IPv6 address"),
            ("[launcher]\nnamespace = Invalid.1\n", "expected a lowercase Compose name"),
            ("[launcher]\nwait_timeout = -1\n", "expected 0 to wait without a limit"),
            ("[launcher]\ndocker_env_enable = maybe\n", "expected true or false"),
            ("[terminal_server]\ncommand_wait_seconds = 241\n", "expected 0 to return at once or at most 240 seconds"),
            ("[terminal_server]\ncommand_wait_seconds = -1\n", "expected 0 to return at once or at most 240 seconds"),
            ("[webui]\nprt = 3030\n", "unknown setting"),
            ("[web]\nport = 3030\n", "unknown section"),
            ("[webui]\nport = 3030\nport = 3031\n", "already exists"),
        ):
            with self.subTest(ini=ini):
                self.path.write_text(ini, encoding="utf-8")
                with (
                    patch("loaf.cli.subprocess.run") as run,
                    redirect_stderr(io.StringIO()) as diagnostics,
                    self.assertRaises(SystemExit) as result,
                ):
                    cli.main(["--project-dir", str(self.project), "run", "offline"])
                run.assert_not_called()
                self.assertEqual(result.exception.code, 2)
                self.assertIn("config.ini", diagnostics.getvalue())
                self.assertIn(error, diagnostics.getvalue())

    # Configured model file and timeout apply, but command-line flags override them.
    def test_configured_deployment_model_file_and_timeout_can_be_overridden(self):
        self.path.write_text(
            "[launcher]\nnamespace = v2\nmodels_file = model list.ini\nwait_timeout = 420\n",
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
        self.assertFalse((self.project / ".run.lock").exists())
        run.assert_not_called()
        override_run.assert_not_called()

    # Serving forwards every WebUI setting under its LOAF_WEBUI_ prefix.
    def test_serving_applies_webui_settings(self):
        self.path.write_text(
            "[webui]\nbind_address = ::1\nport = 3100\nauth = false\n"
            "api_keys_enable = false\nmcpo_tools = none\n"
            "subagents = false\nsubagents_max_concurrent = 3\nsubagents_background = true\n"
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
            "SUBAGENTS_BACKGROUND": "true", "SUBAGENTS_MAX_BACKGROUND": "2", "CODE_EXECUTION": "false",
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
                self.path.write_text(f"[webui]\n{line}\n", encoding="utf-8")
                with self.assertRaisesRegex(config.ConfigError, line.split()[0]):
                    config.load(self.path.parent)

    # Environment flags win over INI test opt-ins; falsey GPU wins over docker.
    def test_verification_environment_overrides_ini_opt_ins(self):
        self.path.write_text(
            "[launcher]\nnamespace = v2\n[tests]\nrun_docker_tests = true\nrun_gpu_tests = true\n"
            "allow_legacy_terminal_bridge = true\nuse_memory_tmp = true\n",
            encoding="utf-8",
        )
        (self.project / "python-package/tests").mkdir(parents=True)
        env = {key: value for key, value in os.environ.items() if key not in (
            "RUN_DOCKER_TESTS", "RUN_GPU_TESTS", "RUN_CATALOG_TESTS", "ALLOW_LEGACY_TERMINAL_BRIDGE",
            "USE_MEMORY_TMP",
        )}
        env["RUN_GPU_TESTS"] = "0"
        with (
            patch.dict(os.environ, env, clear=True),
            patch("loaf.cli.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run,
        ):
            self.assertEqual(cli.main(["--project-dir", str(self.project), "test"]), 0)
        child_env = run.call_args.kwargs["env"]
        self.assertEqual(
            [child_env[flag] for flag in ("RUN_DOCKER_TESTS", "RUN_GPU_TESTS", "RUN_CATALOG_TESTS")],
            ["1", "0", "0"],
        )
        self.assertEqual(child_env["ALLOW_LEGACY_TERMINAL_BRIDGE"], "1")
        self.assertEqual(child_env["USE_MEMORY_TMP"], "1")

    # --cpu forces the CPU workflow and disables GPU tests.
    def test_verification_cpu_overrides_gpu_settings(self):
        (self.project / "python-package/tests").mkdir(parents=True)
        with (
            patch.dict(os.environ, RUN_DOCKER_TESTS="0", RUN_GPU_TESTS="1", RUN_CPU_TESTS="0"),
            patch("loaf.cli.subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run,
        ):
            self.assertEqual(cli.main(["--project-dir", str(self.project), "test", "--cpu"]), 0)
        child_env = run.call_args.kwargs["env"]
        self.assertEqual([child_env[flag] for flag in ("RUN_DOCKER_TESTS", "RUN_CPU_TESTS", "RUN_GPU_TESTS")],
                         ["1", "1", "0"])


# CFG-1/CTL-8: explicit synchronization between the Luntu database and local config files.
class ConfigSyncTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf sync ")
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name).resolve()
        self.config_dir = self.project / "config"
        self.config_dir.mkdir()
        self.config_dir.joinpath("config.ini").write_text(
            "[webui]\nport = 3000\n[online]\nenabled = false\n", encoding="utf-8")
        self.layers = (assets.config_dir(), self.config_dir)
        self.settings = config.load(*self.layers)
        self.scope = cli.Scope(self.project, self.config_dir, None, self.layers, self.settings,
                               "loaf", "loaf", False)
        self.db = {name: value for name, value in config.layer_texts(*self.layers).items()
                   if config.in_database(name)}
        self.compose = cli.Compose(self.project, settings=self.settings)
        self.args = SimpleNamespace(dry_run=False, yes=True, save_only=True, wait_timeout=300)

    def make_store(self):
        db = dict(self.db)
        return SimpleNamespace(settings=lambda: db)

    def test_ui_to_cli_writes_local_ui_file_after_showing_changes(self):
        db = dict(self.db)
        db["webui.port"] = "3100"
        with (patch.object(cli.luntu, "has_store", return_value=True),
              patch.object(cli.luntu, "open_store", return_value=SimpleNamespace(settings=lambda: db)),
              patch.object(cli, "running_services", return_value={"luntu"}),
              patch.object(cli, "require_luntu"), redirect_stdout(io.StringIO()) as output):
            self.assertEqual(cli.config_command(self.args, self.scope, self.compose, ["ui-2-cli"], timeout=300), 0)
        self.assertIn("webui.port: 3000 -> 3100", output.getvalue())
        target = self.config_dir / config.LOCAL_UI_CONFIG_NAME
        self.assertIn("port = 3100", target.read_text(encoding="utf-8"))
        self.assertEqual(config.load(*self.layers).port, 3100)

    def test_cli_to_ui_shows_database_changes_and_saves_them(self):
        self.config_dir.joinpath("config.local.ini").write_text("[webui]\nport = 3300\n", encoding="utf-8")
        scope = cli.Scope(self.project, self.config_dir, None, self.layers, config.load(*self.layers),
                          "loaf", "loaf", False)
        saved = {}
        with (patch.object(cli.luntu, "has_store", return_value=True),
              patch.object(cli.luntu, "open_store", return_value=self.make_store()),
              patch.object(cli, "running_services", return_value={"luntu"}),
              patch.object(cli, "require_luntu"),
              redirect_stdout(io.StringIO()) as output):
            def capture(project, namespace, changes, **kw):
                saved.update(changes)
            with patch.object(cli.luntu, "save_settings", side_effect=capture):
                self.assertEqual(cli.config_command(self.args, scope, self.compose, ["cli-2-ui"], timeout=300), 0)
        self.assertIn("webui.port: 3000 -> 3300", output.getvalue())
        self.assertEqual(saved.get("webui.port"), "3300")

    def test_config_sync_requires_confirmation_without_yes(self):
        db = dict(self.db)
        db["webui.port"] = "3100"
        args = SimpleNamespace(dry_run=False, yes=False, save_only=True, wait_timeout=300)
        with (patch.object(cli.luntu, "has_store", return_value=True),
              patch.object(cli.luntu, "open_store", return_value=SimpleNamespace(settings=lambda: db)),
              patch.object(cli, "running_services", return_value={"luntu"}),
              patch.object(cli, "require_luntu"), patch("sys.stdin.isatty", return_value=False),
              redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors):
            self.assertEqual(cli.config_command(args, self.scope, self.compose, ["ui-2-cli"], timeout=300), 1)
        self.assertIn("Confirm in a terminal, or add --yes", errors.getvalue())
        self.assertFalse((self.config_dir / config.LOCAL_UI_CONFIG_NAME).exists())

    # The command line accepts every option that the help lists for both directions.
    def test_the_command_line_takes_the_options_of_both_directions(self):
        for command in (["ui-2-cli", "--yes"], ["cli-2-ui", "--yes", "--save-only", "--wait-timeout", "30"]):
            with self.subTest(command=command), patch.object(cli, "config_command", return_value=0) as run:
                self.assertEqual(cli.main(["--project-dir", str(self.project), "config", *command]), 0)
                self.assertTrue(run.call_args.args[0].yes)

    def test_list_names_the_local_files_when_luntu_is_not_running_and_ignores_a_stale_copy(self):
        self.config_dir.joinpath("config.local.ini").write_text("[webui]\nport = 3300\n", encoding="utf-8")
        cli.luntu.write_copy(self.project, "loaf", {"webui.port": "3400"})
        with patch.object(cli, "running_services", return_value=set()), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.config_command(self.args, self.scope, self.compose, ["list"], timeout=300), 0)
        text = output.getvalue()
        lines = text.splitlines()
        self.assertEqual(lines[0], cli.runtime_environment())
        self.assertTrue(lines[0].startswith(f"loaf {assets.release_version()}"))
        self.assertTrue(any(channel in lines[0] for channel in ("source checkout", "standalone", "Debian package")),
                        lines[0])
        indent = " " * len("Settings source: ")
        self.assertEqual(lines[1], "Settings source: packaged defaults")
        self.assertIn(indent + str(self.config_dir / "config.ini"), lines)
        self.assertIn(indent + str(self.config_dir / "config.local.ini"), lines)
        blank = lines.index("")
        self.assertGreater(blank, 3)
        self.assertIn(" = ", lines[blank + 1])
        self.assertIn("webui.port = 3300", text)
        self.assertNotIn("webui.port = 3400", text)

    def test_list_names_the_database_while_luntu_is_running(self):
        self.config_dir.joinpath("config.local.ini").write_text("[webui]\nport = 3300\n", encoding="utf-8")
        cli.luntu.write_copy(self.project, "loaf", {"webui.port": "3400"})
        with patch.object(cli, "running_services", return_value={"luntu"}), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.config_command(self.args, self.scope, self.compose, ["list"], timeout=300), 0)
        text = output.getvalue()
        lines = text.splitlines()
        self.assertEqual(lines[1], "Settings source: the Luntu settings database (volume loaf-luntu)")
        self.assertEqual(lines[2], "")
        self.assertIn("webui.port = 3400", text)

    def test_set_before_luntu_started_writes_the_local_override_and_names_its_source(self):
        args = SimpleNamespace(dry_run=False, yes=True, save_only=False, wait_timeout=300)
        with patch.object(cli, "running_services", return_value=set()), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.config_command(args, self.scope, self.compose, ["set", "webui.port=3300"],
                                                timeout=300), 0)
        text = output.getvalue()
        self.assertIn("Settings source: packaged defaults\n", text)
        local = self.config_dir / config.LOCAL_CONFIG_NAME
        self.assertIn("port = 3300", local.read_text(encoding="utf-8"))
        self.assertEqual(config.load(*self.layers).port, 3300)

    def test_set_dry_run_before_luntu_started_names_the_local_file_without_writing(self):
        args = SimpleNamespace(dry_run=True, yes=False, save_only=False, wait_timeout=300)
        with patch.object(cli, "running_services", return_value=set()), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.config_command(args, self.scope, self.compose, ["set", "webui.port=3300"],
                                                timeout=300), 0)
        self.assertIn("Save in " + str(self.config_dir / config.LOCAL_CONFIG_NAME), output.getvalue())
        self.assertFalse((self.config_dir / config.LOCAL_CONFIG_NAME).exists())


# --- CFG-1: config.local.ini beside config.ini in every layer ---
class LocalSettingsTests(unittest.TestCase):
    def folder(self):
        folder = tempfile.TemporaryDirectory(prefix="loaf local ")
        self.addCleanup(folder.cleanup)
        return Path(folder.name).resolve()

    # A layer holding only the checkout's config.ini, so that this installation's config.local.ini stays out.
    def packaged(self):
        directory = self.folder()
        shutil.copy(ROOT / "config" / "config.ini", directory / "config.ini")
        return directory

    # The packaged config.ini holds exactly the built-in default of every setting, and no other key.
    def test_the_packaged_config_ini_equals_the_built_in_defaults(self):
        path = ROOT / "config" / "config.ini"
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(path, encoding="utf-8")
        listed = {(section, key) for section in parser.sections() for key in parser[section]}
        known = {(section, key) for section, keys in config.SECTIONS.items() for key in keys} - {("launcher", "system_config")}
        self.assertEqual(listed, known)
        defaults = config.Settings()
        self.assertEqual(config.load(self.packaged()), defaults)
        for section, key in sorted(known):
            name = config.FIELD_NAMES.get((section, key), key)
            with self.subTest(setting=f"[{section}] {key}"):
                self.assertEqual(config.SECTIONS[section][key](parser[section][key]), getattr(defaults, name))

    # The example turns every optional service on, loads on top of the defaults and changes nothing else.
    def test_the_example_local_settings_turn_every_optional_service_on(self):
        local = self.folder()
        shutil.copy(ROOT / "docs/examples/config/config.local.ini", local / "config.local.ini")
        defaults = config.load(self.packaged())
        settings = config.load(self.packaged(), local)
        for name in ("terminal_server_enabled", "mcpo_enabled", "web_search_enabled", "research_training_enabled",
                     "research_ui_prepare", "online", "insight_telemetry_enabled", "insight_openlit_enabled"):
            with self.subTest(setting=name):
                # The research and insight services take true, manual or false.
                self.assertIn(getattr(defaults, name), (False, "false"))
                self.assertIn(getattr(settings, name), (True, "true"))
        parser = configparser.ConfigParser(interpolation=None)
        parser.read(ROOT / "docs/examples/config/config.local.ini", encoding="utf-8")
        listed = {config.FIELD_NAMES.get((section, key), key) for section in parser.sections() for key in parser[section]}
        changed = {field.name for field in dataclasses.fields(config.Settings)
                   if getattr(settings, field.name) != getattr(defaults, field.name)}
        self.assertEqual(changed, listed)

    # config.local.ini overrides the same layer's config.ini key by key; the other keys keep their value.
    def test_the_local_file_overrides_its_layers_file_per_key(self):
        project = self.folder()
        (project / "config.ini").write_text("[webui]\nport = 3100\nauth = false\n[mcpo]\nenabled = true\n",
                                            encoding="utf-8")
        (project / "config.local.ini").write_text("[webui]\nport = 3200\n", encoding="utf-8")
        settings = config.load(project)
        self.assertEqual((settings.port, settings.auth, settings.mcpo_enabled), (3200, False, True))
        # A later layer still wins over an earlier layer's local file.
        upper = self.folder()
        (upper / "config.ini").write_text("[webui]\nport = 3300\n", encoding="utf-8")
        self.assertEqual(config.load(project, upper).port, 3300)
        (upper / "config.local.ini").write_text("[webui]\nauth = true\n", encoding="utf-8")
        self.assertEqual((config.load(project, upper).port, config.load(project, upper).auth), (3300, True))

    # A local file alone works, and an error names the local file, not config.ini.
    def test_errors_in_the_local_file_name_it(self):
        project = self.folder()
        (project / "config.ini").write_text("[webui]\nport = 3100\n", encoding="utf-8")
        local = project / "config.local.ini"
        for text, message in (("[webui]\nport = many\n", "port"), ("[webui]\nnope = 1\n", "unknown setting"),
                              ("[nope]\nport = 1\n", "unknown section"), ("[webui\n", "")):
            with self.subTest(text=text):
                local.write_text(text, encoding="utf-8")
                with self.assertRaises(config.ConfigError) as caught:
                    config.load(project)
                self.assertIn(str(local), str(caught.exception))
                self.assertIn(message, str(caught.exception))
        local.write_text("[webui]\nport = 3400\n", encoding="utf-8")
        (project / "config.ini").unlink()
        self.assertEqual(config.load(project).port, 3400)

    # Only a project can move or skip the system layer, in its config.ini or its config.local.ini.
    def test_system_config_is_the_projects_decision_in_either_file(self):
        defaults, system, project = self.folder(), self.folder(), self.folder()
        other = self.folder()
        (other / "config.ini").write_text("[webui]\nport = 3500\n", encoding="utf-8")
        (project / "config.local.ini").write_text(f"[launcher]\nsystem_config = {other}\n", encoding="utf-8")
        (system / "config.ini").write_text("[webui]\nport = 3600\n", encoding="utf-8")
        with patch.dict(os.environ, {"LOAF_SYSTEM_CONFIG_DIR": str(system)}):
            self.assertEqual(config.layers(defaults, project), (defaults, other, project))
            (project / "config.local.ini").unlink()
            self.assertEqual(config.layers(defaults, project), (defaults, system, project))
            for name in ("config.ini", "config.local.ini"):
                with self.subTest(file=name):
                    (system / name).write_text("[launcher]\nsystem_config =\n", encoding="utf-8")
                    with self.assertRaisesRegex(config.ConfigError, f"{re.escape(str(system / name))}: set .*system_config"):
                        config.layers(defaults, project)
                    (system / name).unlink(missing_ok=True)
                    (system / "config.ini").write_text("[webui]\nport = 3600\n", encoding="utf-8")
