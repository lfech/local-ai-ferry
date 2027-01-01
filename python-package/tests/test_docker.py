"""Check Compose contracts, images, and disposable Docker workflows."""

from concurrent.futures import ThreadPoolExecutor
import dataclasses
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from loaf import cli, config, proxypolicies, transfer
from loaf.testgroups import optional
from tests import DATA, TESTS_DIR, test_docker_gpu
from tests.docker_support import (
    DEFAULT_IMAGES, DOCKER_COMPOSE, PROJECT_IMAGES, command, compose_command, compose_config,
)


DOCKER_DIR = DATA / "docker"
# The bearer key of the terminal server, the only secret that it and Open WebUI mount.
TERMINAL_SECRETS = ("luntu", "/run/secrets", True, "secrets/terminal")


class ModelScratchTests(unittest.TestCase):
    # The scratch location and remount hint follow USE_MEMORY_TMP and free space.
    def test_space_warning_and_remount_size_follow_the_selected_directory(self):
        mib = 1024 ** 2
        for memory, free, expected_path in (
            ("0", 1024, "/var/tmp"), ("0", 512, "/var/tmp"),
            ("1", 1024, "/tmp"), ("1", 512, "/tmp"),
        ):
            with self.subTest(memory=memory, free=free):
                usage = SimpleNamespace(used=512 * mib, free=free * mib)
                output = io.StringIO()
                with (
                    patch.dict(os.environ, USE_MEMORY_TMP=memory),
                    patch.object(test_docker_gpu.shutil, "disk_usage", return_value=usage) as disk_usage,
                    patch.object(sys, "__stderr__", output),
                ):
                    self.assertEqual(test_docker_gpu.model_scratch_directory(), Path(expected_path))
                disk_usage.assert_called_once_with(Path(expected_path))
                warning = output.getvalue()
                if free >= 1024:
                    self.assertEqual(warning, "")
                else:
                    self.assertIn(f"1 GiB in {expected_path}", warning)
                    if memory == "1":
                        self.assertIn("mount -o remount,size=1844M /tmp", warning)
                    else:
                        self.assertNotIn("mount -o", warning)

    # The shared Granite download outlives the CPU group, whose end runs the module cleanups, for the GPU group.
    def test_shared_download_outlives_each_group_of_the_run(self):
        def download(model, folder):
            (folder / "model.gguf").write_bytes(b"GGUF")
            return model

        def group():
            # One group of loaf test: a top-level suite whose end tears down its modules.
            class User(unittest.TestCase):
                def test_import(self):
                    folder, _ = test_docker_gpu.download_granite()
                    self.assertTrue((folder / "model.gguf").is_file())

            result = unittest.TestResult()
            unittest.TestSuite([User("test_import")]).run(result)
            self.assertEqual(result.errors + result.failures, [])

        exits = []
        with (patch.dict(test_docker_gpu.DOWNLOADS, clear=True),
              patch.object(test_docker_gpu.models, "download_chat", side_effect=download) as fetch,
              patch.object(test_docker_gpu.atexit, "register", side_effect=exits.append)):
            self.addCleanup(lambda: [cleanup() for cleanup in exits])
            group()
            group()
            folder, _ = test_docker_gpu.download_granite()
        fetch.assert_called_once()
        # The process's exit removes it.
        self.assertTrue(folder.is_dir())
        for cleanup in exits:
            cleanup()
        self.assertFalse(folder.exists())


class CommandRunnerTests(unittest.TestCase):
    # Decoding is always UTF-8, regardless of the host's locale.
    def test_utf8_output_is_decoded_independently_of_windows_locale(self):
        output = command([
            sys.executable, "-c",
            "import sys; sys.stdout.buffer.write('Gr\\u00fc\\u00dfe \\U0001f680'.encode('utf-8'))",
        ])
        self.assertEqual(output, "Gr\u00fc\u00dfe \U0001f680")

    # A failing command reports its status and both captured streams.
    def test_failure_includes_the_command_exit_status_and_both_streams(self):
        args = [
            sys.executable, "-c",
            "import sys; print('partial'); sys.stderr.buffer.write('caf\\u00e9'.encode('utf-8')); sys.exit(3)",
        ]
        with self.assertRaises(AssertionError) as failure:
            command(args)
        self.assertIn(repr(args), str(failure.exception))
        self.assertIn("exited with status 3", str(failure.exception))
        self.assertIn("stdout\npartial", str(failure.exception))
        self.assertIn("stderr\ncafé", str(failure.exception))

    # A timeout keeps whatever output the child produced before it was killed.
    def test_timeout_includes_partial_output(self):
        args = ["docker", "compose", "up"]
        timeout = subprocess.TimeoutExpired(args, 10, output=b"starting\n", stderr=b"waiting\xc4\n")
        with patch("tests.docker_support.subprocess.run", side_effect=timeout):
            with self.assertRaisesRegex(AssertionError, "(?s)timed out after 10s.*starting.*waiting\ufffd"):
                command(args, timeout=10)

    # Diagnostic mode replaces undecodable bytes instead of failing.
    def test_raw_diagnostic_bytes_can_be_replaced(self):
        output = command([
            sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'log: \\xc4')",
        ], decode_errors="replace")
        self.assertEqual(output, "log: \ufffd")

    # Structured consumers get a decode error for invalid UTF-8.
    def test_structured_output_rejects_invalid_utf8(self):
        with self.assertRaises(UnicodeDecodeError):
            command([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'log: \\xc4')"])


# SRV-1, SRV-4, LCH-6, SYS-6, NET-1, NET-2, NET-3, NET-4
@optional("docker")
class ComposeContractTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE,)

    # Render the default deployment once for all contract checks.
    @classmethod
    def setUpClass(cls):
        cls.rendered = compose_config()
        cls.services = cls.rendered["services"]

    # Every service belongs to one profile, uses local images and is not scaled.
    def test_profiles_use_local_singletons(self):
        self.assertEqual(set(self.services), {service for group in cli.SERVICES.values() for service in group})
        for profile, names in cli.SERVICES.items():
            for name in names:
                with self.subTest(service=name):
                    service = self.services[name]
                    self.assertEqual(service["profiles"], [profile])
                    self.assertEqual(service["scale"], 1)
                    self.assertEqual(service["pull_policy"], "never")

    # Accounts own their chats. Administrators cannot read or export other accounts’ chats.
    def test_webui_admins_cannot_open_or_export_other_accounts_chats(self):
        for name in ("open-webui", "open-webui-online"):
            environment = self.services[name]["environment"]
            with self.subTest(service=name):
                self.assertEqual((environment["ENABLE_ADMIN_CHAT_ACCESS"], environment["ENABLE_ADMIN_EXPORT"]),
                                 ("false", "false"))

    # Serving restarts with Docker; the prepared downloader must stay idle.
    def test_serving_services_and_the_terminal_server_restart_with_docker(self):
        rendered = compose_config(profiles=(*cli.PROFILES, "terminal"))["services"]
        for name, service in rendered.items():
            with self.subTest(service=name):
                # A prepared downloader must not start by itself on an offline host.
                self.assertEqual(service["restart"], "no" if name == "ollama-download" else "unless-stopped")

    # Only core services build locally; optional images come from the package.
    def test_only_core_images_have_local_build_contexts(self):
        builders = {name for name, service in self.services.items() if "build" in service}
        self.assertEqual(builders, {"ollama-download", "ollama-offline", "open-webui"})
        # The downloader service keeps the stage and image name ollama-online from before its rename.
        for name, stage in (("ollama-download", "ollama-online"), ("ollama-offline", "ollama-offline")):
            with self.subTest(service=name):
                build = self.services[name]["build"]
                self.assertEqual(Path(build["context"]).resolve(), (DOCKER_DIR / "ollama").resolve())
                self.assertEqual(build["target"], stage)

    # Dockerfiles and secret files must live inside the Buildx contexts.
    def test_build_inputs_stay_inside_their_contexts(self):
        # Compose before 5.7.0 grants Buildx read access only to build contexts.
        # A Dockerfile or file secret elsewhere fails with Buildx 0.37.2 and newer.
        rendered = compose_config(profiles=(*cli.PROFILES, "terminal"))
        builds = {name: service["build"] for name, service in rendered["services"].items() if "build" in service}
        self.assertEqual(set(builds), {"ollama-download", "ollama-offline", "open-webui", "terminal-server"})
        for name, build in builds.items():
            with self.subTest(service=name):
                context = Path(build["context"]).resolve()
                self.assertTrue(context.is_relative_to(DOCKER_DIR.resolve()))
                dockerfile = (context / build.get("dockerfile", "Dockerfile")).resolve()
                self.assertTrue(dockerfile.is_file())
                self.assertTrue(dockerfile.is_relative_to(context), dockerfile)
                for secret in build.get("secrets", ()):
                    definition = rendered["secrets"][secret["source"]]
                    # A secret from an environment variable reads no file.
                    if "file" in definition:
                        self.assertTrue(Path(definition["file"]).resolve().is_relative_to(context), definition)
                    else:
                        self.assertEqual(set(definition), {"name", "environment"}, definition)
                for name, extra in build.get("additional_contexts", {}).items():
                    self.assertTrue(Path(extra).resolve().is_relative_to(DOCKER_DIR.resolve()), (name, extra))

    # All Ollama profiles mount the same named model volume without published ports.
    def test_ollama_profiles_share_model_storage(self):
        self.assertEqual(self.rendered["volumes"]["models"]["name"], "loaf-models")
        for name in ("ollama-download", "ollama-offline", "ollama-connected"):
            with self.subTest(service=name):
                service = self.services[name]
                self.assertTrue(any(
                    mount["source"] == "models" and mount["target"] == "/ollama"
                    for mount in service["volumes"]
                ))
                self.assertFalse(service.get("ports"))

    # Both serving backends use one image, request all GPUs and the default context.
    def test_serving_backends_share_image_and_request_nvidia_devices(self):
        offline = self.services["ollama-offline"]
        connected = self.services["ollama-connected"]
        self.assertEqual(connected["image"], offline["image"])
        for service in (offline, connected):
            with self.subTest(profile=service["profiles"][0]):
                devices = service["deploy"]["resources"]["reservations"]["devices"]
                self.assertIn({"driver": "nvidia", "count": -1, "capabilities": ["gpu"]}, devices)
                self.assertEqual(service["environment"]["OLLAMA_CONTEXT_LENGTH"], "16384")
                self.assertIn("ollama-imports-complete", service["healthcheck"]["test"][1])
                # The driver's compiled kernels outlive the container in the model volume, beside the store.
                self.assertEqual(service["environment"]["CUDA_CACHE_PATH"], "/ollama/cache/cuda")
                self.assertEqual(service["environment"]["CUDA_CACHE_MAXSIZE"], "4294967296")

    # The CPU overlay removes all GPU requests but keeps storage and health checks.
    def test_cpu_override_removes_device_requests_from_both_backends(self):
        rendered = compose_config(cpu=True)
        self.assertEqual(rendered["volumes"], self.rendered["volumes"])
        self.assertEqual(rendered["networks"], self.rendered["networks"])
        for name in ("ollama-offline", "ollama-connected"):
            with self.subTest(service=name):
                service = rendered["services"][name]
                self.assertFalse(service.get("gpus"))
                resources = service.get("deploy", {}).get("resources", {})
                self.assertFalse(resources.get("reservations", {}).get("devices"))
                self.assertEqual(service["environment"]["CUDA_VISIBLE_DEVICES"], "-1")
                self.assertEqual(service["environment"]["NVIDIA_VISIBLE_DEVICES"], "void")
                self.assertEqual(service["image"], self.services[name]["image"])
                self.assertEqual(service["healthcheck"], self.services[name]["healthcheck"])

    # Offline WebUI reaches only the healthy backend over the internal network.
    def test_offline_serving_routes_webui_to_the_healthy_internal_backend(self):
        # The measurement workers reach Ollama over a second internal network (RUI-6).
        self.assertEqual(set(self.services["ollama-offline"]["networks"]), {"inference", "research-llm"})
        for network in ("inference", "research-llm"):
            self.assertTrue(self.rendered["networks"][network]["internal"])
        webui = self.services["open-webui"]
        self.assertEqual(set(webui["networks"]), {"inference", "web", "terminal-control", "search-control"})
        self.assertEqual(webui["ports"][0]["host_ip"], "127.0.0.1")
        self.assertEqual(webui["environment"]["OLLAMA_BASE_URL"], "http://ollama-offline:11434")
        self.assertEqual(webui["environment"]["WEBUI_AUTH"], "true")
        self.assertEqual(webui["depends_on"]["ollama-offline"]["condition"], "service_healthy")

    # Connected serving keeps the offline alias and enables cloud downloads.
    def test_connected_serving_retains_backend_alias_and_allows_downloads(self):
        connected = self.services["ollama-connected"]
        self.assertIn("ollama-offline", connected["networks"]["connected"]["aliases"])
        self.assertFalse(self.rendered["networks"]["connected"].get("internal", False))
        self.assertEqual(connected["environment"]["OLLAMA_NO_CLOUD"], "false")
        webui = self.services["open-webui-online"]
        self.assertEqual(webui["image"], self.services["open-webui"]["image"])
        self.assertEqual(webui["environment"]["OFFLINE_MODE"], "false")
        self.assertEqual(webui["environment"]["OLLAMA_BASE_URL"], "http://ollama-offline:11434")
        self.assertEqual(webui["environment"]["WEBUI_AUTH"], "true")
        self.assertEqual(webui["depends_on"]["ollama-connected"]["condition"], "service_healthy")

    # A named deployment gets distinct images, volumes and networks.
    def test_versioned_compose_uses_separate_images_and_volumes(self):
        namespace = config.namespace("v1-2")
        rendered = compose_config(namespace)
        self.assertEqual(rendered["name"], namespace)
        self.assertEqual(
            {service["image"] for service in rendered["services"].values()},
            set(transfer.image_names(namespace)),
        )
        self.assertEqual(
            {volume["name"] for volume in rendered["volumes"].values()},
            {f"{namespace}-models", f"{namespace}-chats"},
        )
        self.assertEqual(
            {key: network["name"] for key, network in rendered["networks"].items()},
            {key: f"{namespace}_{key}" for key in rendered["networks"]},
        )

    # INI settings reach Compose; exported variables still beat .env values.
    def test_ini_settings_reach_compose_and_environment_overrides_still_win(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "luntu.ini").write_text(
                "[images]\nollama_image = registry.example/ollama:pinned\nollama_image_hash =\nollama_mode = cpu\n"
                "webui_image = registry.example/webui:pinned\nwebui_image_hash =\n"
                "[ollama]\ncontext_length = 8192\nstartup_timeout = 75\ncuda_visible_devices = 0\n"
                "[openwebui]\nbind_address = ::1\nport = 3101\nauth = false\n"
                "api_keys_enable = false\nmcpo_tools = none\n"
                "subagents = false\nsubagents_max_concurrent = 3\n"
                "subagents_max_background = 2\ncode_execution = false\n"
                "image_generation = true\nimage_prompt_generation = false\nvideo_generation = true\n"
                "video_timeout = 600\nvideo_poll_interval = 2.5\n",
                encoding="utf-8",
            )
            (project / ".env").write_text(
                "OLLAMA_CONTEXT_LENGTH=12288\nOLLAMA_IMAGE=registry.example/ollama:dotenv\n",
                encoding="utf-8",
            )
            env = {
                key: value for key, value in os.environ.items()
                if key not in {
                    "COMPOSE_ENV_FILES", "COMPOSE_DISABLE_ENV_FILE", "CUDA_VISIBLE_DEVICES",
                    "OLLAMA_CONTEXT_LENGTH", "OLLAMA_STARTUP_TIMEOUT", "OPEN_WEBUI_IMAGE", "OLLAMA_MODE",
                }
            }
            env["OLLAMA_IMAGE"] = "registry.example/ollama:shell"
            env["OLLAMA_MODE"] = "full"
            compose = cli.Compose(project, settings=config.load(project))
            with patch.dict(os.environ, env, clear=True):
                env.update(compose.variables())
            step = cli.Step(cli.PROFILES, ("config", "--format", "json"))
            resolved = json.loads(compose_command(compose, step, env=env))
            # The project's .env applies only with docker_env_enable; exported variables win either way.
            enabled = cli.Compose(project, settings=dataclasses.replace(compose.settings, docker_env_enable=True))
            dotenv = json.loads(compose_command(enabled, step, env=env))["services"]
        self.assertEqual(dotenv["ollama-offline"]["environment"]["OLLAMA_CONTEXT_LENGTH"], "12288")
        self.assertEqual(dotenv["ollama-offline"]["build"]["args"]["OLLAMA_IMAGE"], env["OLLAMA_IMAGE"])
        services = resolved["services"]
        self.assertEqual(Path(services["ollama-download"]["build"]["context"]), DOCKER_DIR / "ollama")
        for name in ("ollama-download", "ollama-offline"):
            args = services[name]["build"]["args"]
            self.assertEqual(args["OLLAMA_IMAGE"], env["OLLAMA_IMAGE"])
            self.assertEqual(args["OLLAMA_MODE"], env["OLLAMA_MODE"])
        self.assertEqual(services["open-webui"]["build"]["args"]["OPEN_WEBUI_IMAGE"], "registry.example/webui:pinned")
        offline = services["ollama-offline"]["environment"]
        self.assertEqual(offline["OLLAMA_CONTEXT_LENGTH"], "8192")
        self.assertEqual(offline["OLLAMA_STARTUP_TIMEOUT"], "75")
        self.assertEqual(offline["CUDA_VISIBLE_DEVICES"], "0")
        for name in ("open-webui", "open-webui-online"):
            port, = services[name]["ports"]
            self.assertEqual((port["host_ip"], port["published"], port["target"]), ("::1", "3101", 8080))
            environment = services[name]["environment"]
            expected = {
                "ENABLE_API_KEYS": "false", "LOAF_MCPO_TOOLS": "none",
                "WEBUI_AUTH": "false", "ENABLE_SUBAGENTS": "false", "SUBAGENTS_MAX_CONCURRENT": "3",
                "SUBAGENTS_MAX_ASYNC": "2", "ENABLE_CODE_EXECUTION": "false",
                "CODE_EXECUTION_ENGINE": "pyodide", "ENABLE_CODE_INTERPRETER": "false",
                "CODE_INTERPRETER_ENGINE": "pyodide", "ENABLE_IMAGE_GENERATION": "true",
                "ENABLE_IMAGE_PROMPT_GENERATION": "false", "IMAGES_OPENAI_API_BASE_URL": "",
                "ENABLE_VIDEO_GENERATION": "true",
                "VIDEO_GENERATION_TIMEOUT": "600", "VIDEO_GENERATION_POLL_INTERVAL": "2.5",
            }
            self.assertEqual({key: environment.get(key) for key in expected}, expected)
        self.assertTrue(resolved["networks"]["inference"]["internal"])

    # Retired namespace variables must not retarget the deployment.
    def test_retired_compose_variables_do_not_change_the_deployment(self):
        # loaf sets LOAF_NAMESPACE itself; LOAF_VERSION is the name it had before.
        with patch.dict(os.environ, LOAF_NAMESPACE="other-deployment", LOAF_VERSION="other-deployment"):
            resolved = compose_config()
        self.assertEqual(resolved["name"], "loaf")
        self.assertEqual(resolved["volumes"]["models"]["name"], "loaf-models")
        self.assertEqual(resolved["services"]["open-webui"]["image"], "loaf/open-webui:latest")
        self.assertEqual(resolved["services"]["open-webui"]["ports"][0]["published"], "3000")
        self.assertEqual(Path(resolved["services"]["ollama-download"]["build"]["context"]), DOCKER_DIR / "ollama")



# The Compose configuration of the services that a deployment can switch on (TRM-1, MCP-1, WEB-1, INS-2).
@optional("docker")
class OptionalServiceContractTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE,)

    # The mounts of Luntu's volume and of /run/secrets: a service sees at most its own folder, read-only (CFG-5).
    @staticmethod
    def secret_mounts(service):
        return [(mount["source"], mount["target"], mount.get("read_only"), mount.get("volume", {}).get("subpath"))
                for mount in service.get("volumes", ()) if mount.get("source") == "luntu" or mount["target"] == "/run/secrets"]

    # OpenLIT, its database and the command guard get their secrets from their own folders and none from the environment.
    def test_insight_and_the_guard_mount_only_their_own_secrets(self):
        settings = config.Settings(insight_openlit_enabled="true")
        services = compose_config(profiles=(*cli.PROFILES, "insight", "luntu"), settings=settings)["services"]
        own = {name: [("luntu", "/run/secrets", True, f"secrets/{folder}")] for name, folder in {
            "insight-openlit": "openlit", "insight-openlit-clickhouse": "clickhouse", "luntu-gate": "gate"}.items()}
        own["luntu-guard"] = [("luntu", "/luntu/settings", None, "settings"), ("luntu", "/run/secrets", True, "secrets/guard")]
        for name, mounts in own.items():
            with self.subTest(name):
                self.assertEqual(self.secret_mounts(services[name]), mounts)
                self.assertNotRegex(json.dumps(services[name]["environment"]), r'"[A-Z_]*(PASSWORD|SECRET)":')
        self.assertNotIn("insight-telemetry", {name for name, service in services.items() if self.secret_mounts(service)})

    # RUI-10: of the project, the guard writes only the settings and the folders that hold no code.
    def test_the_guard_mounts_the_project_read_only(self):
        services = compose_config(profiles=(*cli.PROFILES, "luntu"))["services"]
        binds = {mount["source"]: bool(mount.get("read_only")) for mount in services["luntu-guard"]["volumes"] if mount["type"] == "bind"}
        writable = {source for source, read_only in binds.items() if not read_only}
        self.assertTrue(binds["/nonexistent"])
        self.assertEqual(writable, {f"/nonexistent/{name}" for name in (
            "config", "exports", "state", "model-exports", "logs", "install-cache", "luntu-package")})
        proxy = services["luntu-guard-proxy"]["environment"]
        self.assertEqual({proxy[name] for name in proxypolicies.GUARD_WRITES}, writable)

    # Web search adds an internal SearXNG with no published ports.
    def test_web_search_profile_adds_internal_searxng_without_published_ports(self):
        settings = config.Settings(web_search_enabled=True, online=True)
        rendered = compose_config(profiles=(*cli.PROFILES, "web-search"), settings=settings)
        service = rendered["services"]["searxng"]
        self.assertEqual(service["profiles"], ["web-search"])
        self.assertEqual(set(service["networks"]), {"search-control", "web"})
        self.assertTrue(rendered["networks"]["search-control"]["internal"])
        self.assertNotIn("ports", service)
        self.assertIn("ALL", service["cap_drop"])
        self.assertTrue(all(mount["type"] == "tmpfs" for mount in service["volumes"]))
        # Without a settings mount, the image's copy must stay readable when the build input is owner-only.
        dockerfile = (DOCKER_DIR / "searxng" / "Dockerfile").read_text()
        self.assertIn("COPY --chmod=0644 settings.yml /etc/searxng/settings.yml", dockerfile)
        webui = rendered["services"]["open-webui"]
        self.assertEqual(webui["environment"]["ENABLE_WEB_SEARCH"], "true")
        self.assertEqual(webui["environment"]["WEB_SEARCH_ENGINE"], "searxng")
        self.assertEqual(webui["environment"]["SEARXNG_QUERY_URL"], "http://searxng:8080/search")
        # Offline, Open WebUI offers no search that could not answer (CTL-4).
        offline = compose_config(profiles=(*cli.PROFILES, "web-search"), settings=config.Settings(web_search_enabled=True, online=False))
        self.assertEqual(offline["services"]["open-webui"]["environment"]["ENABLE_WEB_SEARCH"], "false")

    # The terminal server stays on its private control network with the key secret.
    def test_optional_terminal_uses_the_internal_control_network_and_private_key(self):
        namespace = config.namespace("terminal-contract")
        rendered = compose_config(namespace, profiles=(*cli.PROFILES, "terminal"))
        services = rendered["services"]
        terminal = services["terminal-server"]
        self.assertEqual(terminal["image"], "loaf/open-terminal:terminal-contract")
        self.assertEqual(terminal["pull_policy"], "never")
        self.assertEqual(set(terminal["networks"]), {"terminal-control"})
        self.assertTrue(rendered["networks"]["terminal-control"]["internal"])
        self.assertFalse(terminal.get("ports"))
        self.assertTrue(terminal["read_only"])
        webui_data, = [mount for mount in terminal["volumes"] if mount["target"] == "/var/lib/loaf-webui"]
        self.assertEqual(webui_data["source"], "chats")
        self.assertEqual(rendered["volumes"]["chats"]["name"], f"{namespace}-chats")
        self.assertTrue(webui_data["read_only"])
        self.assertEqual(self.secret_mounts(terminal), [TERMINAL_SECRETS])
        for name, service in services.items():
            self.assertFalse(service.get("secrets"), name)
            if name != "terminal-server":
                self.assertEqual(self.secret_mounts(service), [], name)
        for webui in ("open-webui", "open-webui-online"):
            self.assertIn("terminal-control", services[webui]["networks"])

    # Both WebUI services get the key and access mode when the terminal is enabled.
    def test_enabled_terminal_gives_both_webui_services_the_key_for_their_connection(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = config.Settings(terminal_server_enabled=True, terminal_server_webui_access="users")
            services = compose_config(profiles=(*cli.PROFILES, "terminal"), settings=settings)["services"]
        for name in ("open-webui", "open-webui-online"):
            with self.subTest(service=name):
                self.assertEqual(self.secret_mounts(services[name]), [TERMINAL_SECRETS])
                self.assertEqual(services[name]["environment"]["LOAF_TERMINAL_WEBUI_ACCESS"], "users")
        self.assertEqual(self.secret_mounts(services["ollama-offline"]), [])


@optional("docker")
class BuiltImageTests(unittest.TestCase):
    preconditions = PROJECT_IMAGES

    # Check selected environment defaults and the entrypoint of an image.
    def assert_image_config(self, image, environment, *, entrypoint=None):
        [details] = json.loads(command(["docker", "image", "inspect", image]))
        image_config = details["Config"]
        values = dict(item.split("=", 1) for item in image_config["Env"])
        self.assertEqual({key: values.get(key) for key in environment}, environment)
        if entrypoint is not None:
            self.assertEqual(image_config["Entrypoint"], entrypoint)

    # The downloader image shares the model store with serving.
    def test_downloader_image_uses_shared_model_storage(self):
        self.assert_image_config(DEFAULT_IMAGES[0], {
            "OLLAMA_MODELS": "/ollama/models", "OLLAMA_NOPRUNE": "true",
        })

    # The serving image defaults to offline mode and the documented context.
    def test_gpu_image_uses_offline_wrapper_and_default_context(self):
        self.assert_image_config(DEFAULT_IMAGES[1], {
            "OLLAMA_MODELS": "/ollama/models", "OLLAMA_NOPRUNE": "true",
            "OLLAMA_NO_CLOUD": "1", "OLLAMA_CONTEXT_LENGTH": "16384",
        }, entrypoint=["/usr/local/bin/start-ollama-offline"])

    # The WebUI image starts offline against the local Ollama backend.
    def test_webui_image_defaults_to_local_offline_inference(self):
        self.assert_image_config(DEFAULT_IMAGES[2], {
            "OLLAMA_BASE_URL": "http://ollama-offline:11434", "OFFLINE_MODE": "true",
            "HF_HUB_OFFLINE": "1", "ENABLE_OPENAI_API": "false",
        }, entrypoint=["python3", "/usr/local/lib/loaf/start-webui.py"])


# OLL-1
@optional("docker")
class ShellHelperTests(unittest.TestCase):
    preconditions = PROJECT_IMAGES[:1]

    # Run one named case from the shared shell-check script in the image.
    def check_script(self, case):
        command([
            "docker", "run", "--rm", "--pull", "never", "--network", "none", "-i",
            "--env", "DISPOSABLE_SCRIPT_TEST=1",
            "--mount", f"type=bind,source={DOCKER_DIR / 'ollama/export-modelfiles.sh'},target=/export.sh,readonly",
            "--mount", f"type=bind,source={DOCKER_DIR / 'ollama/start-ollama-offline.sh'},target=/start.sh,readonly",
            "--mount", f"type=bind,source={DOCKER_DIR / 'ollama/ollama-version-guard.sh'},target=/guard.sh,readonly",
            "--entrypoint", "bash", DEFAULT_IMAGES[0], "-s", "--", case,
        ], input=(TESTS_DIR / "script_checks.sh").read_text(encoding="utf-8"), timeout=90)

    # Exports the namespaced definitions plus both multimodal blob kinds.
    def test_exports_namespaced_models_and_both_multimodal_blobs(self):
        self.check_script("export-all")

    # A failed export leaves the previous definition intact.
    def test_failed_export_preserves_previous_definition(self):
        self.check_script("export-atomic")

    # Directory destinations are rejected.
    def test_export_rejects_directory_destinations(self):
        self.check_script("backup-directory")

    # Names are validated before any file is written.
    def test_export_validates_all_names_before_writing(self):
        self.check_script("export-invalid-input")

    # An unreachable Ollama API fails the export.
    def test_export_fails_when_ollama_api_is_unavailable(self):
        self.check_script("export-unavailable-api")

    # An empty catalog exports successfully.
    def test_export_accepts_an_empty_catalog(self):
        self.check_script("export-empty")

    # Startup imports nested definitions and reaps its server on exit.
    def test_startup_recursively_imports_models_and_reaps_server(self):
        self.check_script("startup-import")

    # An unchanged registration is kept instead of imported again.
    def test_startup_keeps_unchanged_registrations(self):
        self.check_script("startup-registered")

    # A model store that a newer Ollama has used is refused.
    def test_ollama_downgrade_is_refused(self):
        self.check_script("ollama-downgrade")

    # With no exports, a signal is forwarded to the server.
    def test_startup_with_no_exports_propagates_sigterm(self):
        self.check_script("startup-signal")

    # A failed import clears readiness and stops the server.
    def test_failed_import_clears_readiness_and_stops_server(self):
        self.check_script("startup-import-failure")

    # An early server exit is detected before the readiness deadline.
    def test_startup_detects_early_server_death(self):
        self.check_script("startup-server-death")

    # A server that never becomes ready hits the startup timeout.
    def test_startup_times_out_when_ollama_is_unready(self):
        self.check_script("startup-timeout")

    # The startup deadline also bounds a hung API request.
    def test_startup_deadline_bounds_a_hung_api_request(self):
        self.check_script("startup-hung-api")

    # An invalid timeout prevents starting a server at all.
    def test_invalid_startup_timeout_prevents_server_creation(self):
        self.check_script("startup-invalid-timeout")

    # A server that fails after readiness propagates its exit status.
    def test_server_failure_after_readiness_propagates_exit_status(self):
        self.check_script("startup-server-error")

    # Only a requested stop keeps the GPU kernel cache; a crashed or killed run leaves a mark that clears it.
    def test_the_gpu_kernel_cache_survives_only_a_requested_stop(self):
        self.check_script("startup-kernel-cache")


@optional("docker")
class DockerTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE, *PROJECT_IMAGES)

    # A volume archive round trip preserves model names and WebUI data.
    def test_archive_round_trip_preserves_model_names_and_webui_data(self):
        prefix = f"loaf-archive-test-{uuid4().hex}"
        fixture = (TESTS_DIR / "archive_checks.sh").read_text(encoding="utf-8")

        # Create one role's volumes and register their removal.
        def create_volumes(role):
            volumes = {f"{prefix}-{role}-{target}": target for target in transfer.VOLUMES.values()}
            for name in volumes:
                command(["docker", "volume", "create", name])
                self.addCleanup(command, ["docker", "volume", "rm", name])
            return volumes

        # Run one scripted phase with the role's volumes mounted.
        def check_fixture(phase, volumes, *, readonly=False):
            mounts = []
            for name, target in volumes.items():
                mount = f"type=volume,source={name},target=/transfer/{target},volume-nocopy"
                mounts.extend(("--mount", mount + ",readonly" if readonly else mount))
            command([
                "docker", "run", "--rm", "--pull", "never", "--network", "none", "-i",
                "--env", "DISPOSABLE_ARCHIVE_TEST=1",
                *mounts, "--entrypoint", "bash", DEFAULT_IMAGES[0], "-s", "--", phase,
            ], input=fixture)

        source = create_volumes("source")
        target = create_volumes("target")
        check_fixture("seed", source)
        with tempfile.TemporaryDirectory(prefix="loaf archive test ") as folder:
            project = Path(folder)
            archive = project / "volumes.tar"
            # volume_command names the volumes directly; the deployment's own names stay untouched.
            transfer.docker_archive(project, transfer.volume_command(volumes=source), archive, "Save test volumes")
            transfer.docker_archive(
                project, transfer.volume_command(restore=True, volumes=target), archive, "Restore test volumes",
                send=True,
            )
        check_fixture("verify", target, readonly=True)

    # Models merge and mirror into another deployment version.
    def test_models_merge_and_mirror_into_another_deployment_version(self):
        prefix = f"loaf-model-transfer-{uuid4().hex}"

        # Create a namespaced model store and register its cleanup.
        def create_store(role):
            version = f"{prefix}-{role}"
            namespace = config.namespace(version)
            volume = next(iter(transfer.volume_names(namespace)))
            image = transfer.image_names(namespace)[0]
            command(["docker", "volume", "create", volume])
            self.addCleanup(command, ["docker", "volume", "rm", volume])
            command(["docker", "image", "tag", DEFAULT_IMAGES[0], image])
            self.addCleanup(command, ["docker", "image", "rm", image])
            return version, volume

        # Run a shell snippet against one model store volume.
        def store_shell(volume, script):
            return command([
                "docker", "run", "--rm", "--pull", "never", "--network", "none",
                "--mount", f"type=volume,source={volume},target=/ollama,volume-nocopy",
                "--entrypoint", "/bin/sh", DEFAULT_IMAGES[0], "-c", script,
            ])

        source, source_volume = create_store("source")
        target, target_volume = create_store("target")
        store_shell(source_volume, "mkdir -p /ollama/models /ollama/config; printf source > /ollama/config/source.model")
        store_shell(target_volume, "mkdir -p /ollama/models /ollama/config; printf local > /ollama/config/local.model")
        with tempfile.TemporaryDirectory(prefix="loaf-model-transfer-") as folder:
            project = Path(folder)
            # setup's settings make the directory a project with the packaged deployment files.
            (project / "config").mkdir()
            for name in ("luntu.ini", "cli.ini"):
                (project / "config" / name).write_bytes((TESTS_DIR / "fixtures/defaults" / name).read_bytes())
            # Every export folder carries a launcher; the fixture stands in for the standalone executable.
            (project / "data/dist").mkdir(parents=True)
            (project / "data/dist/loaf").write_bytes(transfer.EXECUTABLE_HEADER + b"\n__LOAF_PAYLOAD__\n\x1f\x8bfixture")
            launcher = [sys.executable, "-m", "loaf"]
            command([*launcher, "--namespace", source, "export", "models", "--backup-dir", "archives", "--yes"], cwd=project)
            bundle, = (project / "archives").iterdir()
            # Models carry no namespaced resources, so they import into another deployment version.
            restore = [*launcher, "--namespace", target, "import", "models", "--archive", str(bundle), "--yes"]
            command(restore, cwd=project)
            self.assertEqual(store_shell(target_volume, "cd /ollama/config; ls *.model").split(), ["local.model", "source.model"])
            command([*restore, "--delete"], cwd=project)
            self.assertEqual(store_shell(target_volume, "cd /ollama/config; ls *.model").split(), ["source.model"])

    # Stand up the downloader service so stop behavior can be tested.
    def start_stop_fixture(self):
        """Start the packaged downloader service with a lightweight process in a disposable namespace."""
        folder = tempfile.TemporaryDirectory(prefix="loaf-stop-")
        self.addCleanup(folder.cleanup)
        project = Path(folder.name)
        (project / "config").mkdir()
        for name in ("luntu.ini", "cli.ini"):
            (project / "config" / name).write_bytes((TESTS_DIR / "fixtures/defaults" / name).read_bytes())
        version = f"loaf-stop-test-{uuid4().hex}"
        namespace = config.namespace(version)
        volume = f"{namespace}-models"
        image = transfer.image_names(namespace)[0]
        command(["docker", "image", "tag", DEFAULT_IMAGES[0], image])
        self.addCleanup(command, ["docker", "image", "rm", image])
        override = project / "stop-fixture.json"
        override.write_text(json.dumps({"services": {"ollama-download": {
            "entrypoint": ["/bin/sleep", "180"], "init": True, "healthcheck": {"disable": True},
        }}}))
        compose = cli.Compose(project, namespace=namespace, files=[DATA / "compose.yml", override])

        # Run a download-profile Compose step for the fixture.
        def invoke(*args):
            return compose_command(compose, cli.Step(("download",), args))

        self.addCleanup(invoke, "down", "--volumes", "--timeout", "5")
        invoke("up", "-d", "--no-build", "--pull", "never", "ollama-download")
        stop = [sys.executable, "-m", "loaf", "--namespace", version, "stop"]
        return invoke, stop, project, volume, f"{namespace}-ollama-download-1"

    # `docker rm` removes exactly this deployment's resources.
    def test_docker_rm_removes_exactly_the_deployments_resources(self):
        version = f"resource-test-{uuid4().hex}"
        namespace = config.namespace(version)
        key = "a" * 64
        project = {"com.docker.compose.project": namespace}
        terminal = {"loaf.terminal.project": namespace, "loaf.terminal.workspace": key}
        image = transfer.image_names(namespace)[0]
        network, workspace, volume = f"{namespace}_inference", f"{namespace}-terminal-{key}", f"{namespace}-models"

        # Flatten a label map into alternating --label arguments.
        def labels(values):
            return [part for name, value in values.items() for part in ("--label", f"{name}={value}")]

        for kind, names in (("container", (f"{namespace}-ollama-offline-1", workspace)), ("network", (network, workspace)),
                            ("volume", (volume, transfer.terminal_volume(namespace))), ("image", (image,))):
            self.addCleanup(subprocess.run, ["docker", kind, "rm", *(("--force",) if kind == "container" else ()),
                                             *names], capture_output=True)
        command(["docker", "network", "create", "--internal",
                 *labels({**project, "com.docker.compose.network": "inference"}), network])
        command(["docker", "network", "create", "--internal", *labels(terminal), workspace])
        command(["docker", "volume", "create", *labels({**project, "com.docker.compose.volume": "models"}), volume])
        command(["docker", "volume", "create", *labels({"loaf.terminal.project": namespace, "loaf.terminal.users": "true"}),
                 transfer.terminal_volume(namespace)])
        command(["docker", "image", "tag", DEFAULT_IMAGES[0], image])
        command(["docker", "run", "--detach", "--init", "--network", network, "--mount", f"source={volume},target=/data",
                 *labels({**project, "com.docker.compose.service": "ollama-offline"}),
                 "--name", f"{namespace}-ollama-offline-1", "--entrypoint", "/bin/sleep", DEFAULT_IMAGES[0], "180"])
        command(["docker", "create", "--network", workspace, *labels(terminal), "--name", workspace,
                 "--entrypoint", "/bin/true", DEFAULT_IMAGES[0]])

        with tempfile.TemporaryDirectory(prefix="loaf-resources-") as folder:
            loaf = [sys.executable, "-m", "loaf", "--project-dir", folder, "--namespace", version, "docker"]
            listing = command([*loaf, "ps"])
            for name in (f"{namespace}-ollama-offline-1", workspace, image, volume, network):
                self.assertIn(name, listing)
            refused = subprocess.run([*loaf, "rm", "volumes", "--force"], capture_output=True, text=True)
            self.assertEqual(refused.returncode, 1)
            self.assertIn("still has 2 containers", refused.stderr)
            self.assertIn("Removed 7 Docker resources", command([*loaf, "rm", "all", "--force"]))
            self.assertIn("Containers: none", command([*loaf, "ps"]))
        for kind, name in (("container", workspace), ("network", network), ("volume", volume), ("image", image)):
            self.assertEqual(subprocess.run(["docker", kind, "inspect", name], capture_output=True).returncode, 1, name)
        command(["docker", "image", "inspect", DEFAULT_IMAGES[0]])

    # Stopping without removal disables the container but keeps its identity.
    def test_stop_keeps_container_when_removal_is_disabled(self):
        _, stop, project, _, container = self.start_stop_fixture()
        before = command(["docker", "inspect", "--format", "{{.Id}}", container])
        command([*stop, "--no-remove-containers"], cwd=project)
        after = command(["docker", "inspect", "--format", "{{.Id}} {{.State.Running}}", container])
        self.assertEqual(after.split(), [before.strip(), "false"])

    # Stopping removes the container but keeps its named volume and a peer deployment.
    def test_stop_removes_container_and_preserves_its_named_volume(self):
        with ThreadPoolExecutor(max_workers=2) as executor:
            first, second = (executor.submit(self.start_stop_fixture) for _ in range(2))
            invoke, stop, project, volume, container = first.result()
            _, _, _, _, peer = second.result()
        before, peer_before = command(["docker", "inspect", "--format", "{{.Id}}", container, peer]).split()
        invoke("exec", "-T", "ollama-download", "sh", "-c", "printf persisted >/ollama/marker")
        command(stop, cwd=project)
        self.assertEqual(invoke("ps", "--all", "--quiet", "ollama-download").strip(), "")
        self.assertEqual(command(["docker", "inspect", "--format", "{{.Id}} {{.State.Running}}", peer]).split(),
                         [peer_before, "true"])
        self.assertEqual(command(["docker", "volume", "inspect", "--format", "{{.Name}}", volume]).strip(), volume)
        invoke("up", "-d", "--no-build", "--pull", "never", "ollama-download")
        replacement = command(["docker", "inspect", "--format", "{{.Id}}", container]).strip()
        self.assertNotEqual(replacement, before)
        self.assertEqual(invoke("exec", "-T", "ollama-download", "cat", "/ollama/marker"), "persisted")
