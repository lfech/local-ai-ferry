"""Check terminal-server options, per-account lifecycle and the terminal proxy."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, closing, redirect_stderr, redirect_stdout
from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import PackageNotFoundError, version
import importlib.util
import io
import ipaddress
import json
import lzma
import os
from pathlib import Path
import secrets
import shutil
import socket as sockets
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from loaf import cli, config, transfer
from loaf.testing import Precondition
from tests import DATA, StockDefaultsTestCase
from tests.docker_support import (
    DOCKER_COMPOSE, DOCKER_ENGINE_26, PROJECT_IMAGES,
    command, compose_command, docker_server_version, local_image_precondition, poll_fixture_health,
)

try:
    from aiohttp import ClientSession, WSMsgType, web
    from aiohttp.test_utils import TestClient, TestServer
except ImportError:
    ClientSession = None


# Load a terminal-server component from the shipped data directory.
def load_component(name):
    path = DATA / "docker/terminal-server" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"loaf_test_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Answer Docker API calls from a table; a list answers successive calls in turn.
class FakeDocker:
    """Answer Docker API calls from a table; a list answers successive calls in turn."""

    def __init__(self):
        self.responses = {}
        self.calls = []

    async def call(self, method, path, *, body=None, **_):
        self.calls.append((method, path, body))
        answer = self.responses.get((method, path))
        return answer.pop(0) if isinstance(answer, list) else answer


# Key lengths, line endings and byte classes that the launcher must accept or reject.
KEY_FORMAT_CASES = (
    ("minimum length", b"!" + b"k" * 30 + b"~", True),
    ("LF", b"k" * 32 + b"\n", True),
    ("maximum length with CRLF", b"k" * 512 + b"\r\n", True),
    ("too short", b"k" * 31, False),
    ("too long", b"k" * 513, False),
    ("space", b"k" * 32 + b" ", False),
    ("control byte", b"k" * 32 + b"\0", False),
    ("non-ASCII byte", b"k" * 32 + b"\xff", False),
    ("bare CR", b"k" * 32 + b"\r", False),
    ("multiple records", b"k" * 512 + b"\r\n\n", False),
)


# Settings map terminal-server options onto Compose profiles and variables.
class TerminalServerSettingsTests(StockDefaultsTestCase):
    # Selected profiles, a custom secret path and CPU and palette values reach Compose.
    def test_selected_profiles_and_secret_path(self):
        with TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "config").mkdir()
            (project / "config/config.ini").write_text(
                "[terminal_server]\nenabled=true\nsecret_file=private/terminal-server.key\ncpus=3\ntool_palette=reduced\n"
            )

            # A dry run refuses a missing key like a real run, and names the command that creates it.
            with redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(cli.main(["run", "offline", "--project-dir", folder, "--dry-run"]), 1)
            self.assertIn("setup terminal-server-key", errors.getvalue())

            # With the key present, the settings resolve to Compose variables.
            (project / "private").mkdir()
            (project / "private/terminal-server.key").write_text("k" * 64)
            settings = config.load(DATA / "config", project / "config")
            compose = cli.Compose(project, settings=settings)
            self.assertEqual(compose.variables()["LOAF_TERMINAL_SECRET_FILE"], str(project / "private/terminal-server.key"))
            self.assertEqual(compose.variables()["LOAF_TERMINAL_CPUS"], "3")
            self.assertEqual(compose.variables()["LOAF_TERMINAL_WEBUI_ACCESS"], "admins")
            self.assertEqual(compose.variables()["LOAF_TERMINAL_TOOL_PALETTE"], "reduced")
            self.assertEqual(config.Settings().terminal_server_tool_palette, "standard")
            for mode in ("online", "offline", "build", "stop"):
                with self.subTest(mode=mode), redirect_stdout(io.StringIO()) as output:
                    command = ["run", mode] if mode in cli.SERVING else [mode]
                    self.assertEqual(cli.main([*command, "--project-dir", folder, "--dry-run", "-vv"]), 0)
                    self.assertIn("--profile terminal", output.getvalue())
                    # Open WebUI receives the bearer key for its preset connection.
                    self.assertIn("compose.terminal-webui.yml", output.getvalue())
                    if mode in ("online", "offline"):
                        self.assertIn("terminal-server", output.getvalue().splitlines()[-2])
                        self.assertIn("--wait-timeout 300", output.getvalue().splitlines()[-2])

        # Without the setting, the terminal profile and overlay stay out of the plan.
        disabled = cli.Compose(DATA, settings=config.Settings()).command(cli.Step(("offline",), ("up",)))
        self.assertNotIn(str(DATA / "compose.terminal-webui.yml"), disabled)
        stop = cli.plan("offline", terminal_server=False)[0]
        self.assertIn("terminal-server", stop.arguments)
        self.assertEqual(cli.plan("build", terminal_server=True)[-1].arguments[-1], "terminal-server")
        self.assertEqual(cli.plan("offline", terminal_server=True, import_definitions=True)[-1].arguments[-1], "ollama-offline")

    # webui_access selects either admins only or every account.
    def test_webui_access_selects_admins_or_every_account(self):
        with TemporaryDirectory() as folder:
            settings = Path(folder)
            for value in ("admins", "users"):
                (settings / "config.ini").write_text(f"[terminal_server]\nwebui_access = {value}\n")
                self.assertEqual(config.load(DATA / "config", settings).compose_variables()["LOAF_TERMINAL_WEBUI_ACCESS"],
                                 value)

            # Any other value is a configuration error.
            (settings / "config.ini").write_text("[terminal_server]\nwebui_access = everyone\n")
            with self.assertRaisesRegex(config.ConfigError, "webui_access: expected admins or users"):
                config.load(DATA / "config", settings)

    # The WebUI start script derives one terminal connection from the key file.
    def test_webui_start_script_presets_one_terminal_connection_from_the_key(self):
        spec = importlib.util.spec_from_file_location("loaf_test_start_webui", DATA / "docker/open-webui/start-webui.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with TemporaryDirectory() as folder:
            key = Path(folder) / "terminal-server.key"
            self.assertEqual(module.environment({"PATH": "/bin"}, key), {"PATH": "/bin"})
            secret = 'k"\\' + "x" * 30

            # The fixture key includes quotes, a backslash and a trailing CRLF.
            # CodeQL py/clear-text-storage-sensitive-data: a throwaway fixture key
            # for this temp directory, not a real credential.
            key.write_bytes(secret.encode() + b"\r\n")
            environment = module.environment({"PATH": "/bin"}, key)
            connection, = json.loads(environment["TERMINAL_SERVER_CONNECTIONS"])
            self.assertEqual(environment["PATH"], "/bin")
            self.assertEqual(connection, {
                "id": "loaf-terminal", "name": "Open Terminal", "enabled": True, "url": "http://terminal-server:8000",
                "path": "/openapi.json", "auth_type": "bearer", "key": secret, "server_type": "terminal",
                "config": {"access_grants": []},
            })

            # The users setting grants read access to every account.
            every, = json.loads(module.environment({"LOAF_TERMINAL_WEBUI_ACCESS": "users"}, key)
                                ["TERMINAL_SERVER_CONNECTIONS"])
            self.assertEqual(every["config"]["access_grants"],
                             [{"principal_type": "user", "principal_id": "*", "permission": "read"}])
            # Connections that the caller configured stay untouched.
            own = {"TERMINAL_SERVER_CONNECTIONS": "[]"}
            self.assertEqual(module.environment(own, key), own)

    # Missing keys, invalid keys and disabled WebUI auth fail before Docker runs.
    def test_missing_key_and_disabling_auth_fail_before_docker(self):
        with TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "config").mkdir()
            settings = project / "config/config.ini"
            settings.write_text("[terminal_server]\nenabled=true\n")
            with patch.object(cli.Compose, "execute") as execute, redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(cli.main(["run", "offline", "--project-dir", folder]), 1)
                self.assertIn("Terminal server key file is missing", errors.getvalue())
                execute.assert_not_called()

            # An invalid key is rejected without echoing its contents.
            invalid = "a" * 32 + " b"
            (project / config.TERMINAL_SECRET).write_text(invalid)
            with patch.object(cli.Compose, "execute") as execute, redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(cli.main(["run", "offline", "--project-dir", folder]), 1)
                self.assertIn("Invalid terminal server key", errors.getvalue())
                self.assertNotIn(invalid, errors.getvalue())
                execute.assert_not_called()

            # The terminal requires WebUI authentication.
            settings.write_text("[webui]\nauth=false\n[terminal_server]\nenabled=true\n")
            with redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit):
                cli.main(["run", "online", "--project-dir", folder])
            self.assertIn("auth = true", errors.getvalue())

    # The key path is the project config path and at most 512 bytes plus one line ending.
    def test_terminal_key_uses_the_current_path_and_validates_its_maximum_size(self):
        with TemporaryDirectory() as folder:
            project = Path(folder)
            settings = project / "config"
            settings.mkdir()
            current = project / config.TERMINAL_SECRET
            self.assertEqual(cli.Compose(project).terminal_secret_file(), current)

            # A missing key fails; the maximum length passes; a second record fails.
            with self.assertRaises(FileNotFoundError):
                config.read_terminal_secret(current)
            current.write_bytes(b"a" * 512 + b"\r\n")
            config.read_terminal_secret(current)
            current.write_bytes(b"a" * 512 + b"\r\n\n")
            with self.assertRaises(config.ConfigError):
                config.read_terminal_secret(current)

    # A configured but missing APT source fails before services are changed.
    def test_missing_runtime_apt_source_fails_before_changing_services(self):
        with TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "config").mkdir()
            (project / config.TERMINAL_SECRET).write_text("a" * 32)
            (project / "config/config.ini").write_text(
                "[terminal_server]\nenabled=true\napt_source_file=config/missing.list\n",
            )

            with patch.object(cli.Compose, "execute") as execute, redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(cli.main(["run", "offline", "--project-dir", folder]), 1)
            self.assertIn("APT source file is missing", errors.getvalue())
            execute.assert_not_called()

    # --with-apt-repos builds with the configured APT source or repository settings.
    def test_with_apt_repos_builds_the_terminal_image_with_the_apt_settings(self):
        with TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "config").mkdir()
            settings = project / "config/config.ini"

            # Capture status and both streams even when argparse exits.
            def invoke(*arguments):
                with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors:
                    try:
                        status = cli.main(["--project-dir", folder, *arguments])
                    except SystemExit as exit:
                        status = exit.code
                return status, output.getvalue(), errors.getvalue()

            # The option is only valid for build or upgrade with the terminal enabled.
            for content, arguments, message in (
                ("", ("run", "offline", "--with-apt-repos"), "only supported by build and upgrade"),
                ("", ("build", "--with-apt-repos"), "builds only with [terminal_server] enabled = true"),
            ):
                settings.write_text(content)
                with self.subTest(arguments=arguments):
                    status, _, errors = invoke(*arguments, "--dry-run")
                    self.assertEqual(status, 2)
                    self.assertIn(message, errors)

            # The keep-defaults flag maps directly onto its Compose variable.
            for keep in ("true", "false"):
                settings.write_text(f"[terminal_server]\nenabled = true\napt_keep_default_sources = {keep}\n")
                status, output, errors = invoke("build", "--with-apt-repos", "--dry-run", "-vv")
                self.assertEqual(status, 0, errors)
                self.assertIn(f"LOAF_TERMINAL_BUILD_APT_KEEP_DEFAULT_SOURCES={keep}", output)
                self.assertNotIn("LOAF_TERMINAL_BUILD_APT_SOURCE_FORMAT", output)
                self.assertNotIn("LOAF_TERMINAL_BUILD_APT_REPOSITORY_DIR", output)

            settings.write_text("[terminal_server]\nenabled = true\napt_source_file = config/mirror.list\n")
            # A dry run refuses a missing source like a real build.
            status, _, errors = invoke("build", "--with-apt-repos", "--dry-run")
            self.assertEqual(status, 1)
            self.assertIn("APT source file is missing", errors)
            (project / "config/mirror.list").write_text("deb http://mirror.invalid/debian trixie main\n")
            status, output, _ = invoke("build", "--with-apt-repos", "--dry-run", "-vv")
            self.assertEqual(status, 0)
            self.assertIn("LOAF_TERMINAL_BUILD_APT_SOURCE_FORMAT=list", output)
            self.assertNotIn("base image's APT sources", output)

            # Without the option, the build keeps the base image's sources and says how to use the configured one.
            status, output, _ = invoke("build", "--dry-run", "-vv")
            self.assertEqual(status, 0)
            self.assertNotIn("LOAF_TERMINAL_BUILD_APT", output)
            self.assertIn("Add --with-apt-repos to build it with the [terminal_server] APT settings.", output)
            # A repository serves a build on its own, with the source that the launcher writes for it.
            (project / "mirror").mkdir()
            (project / "mirror/Packages").write_text("")
            settings.write_text("[terminal_server]\nenabled = true\napt_repository_dir = mirror\n")
            status, output, _ = invoke("build", "--with-apt-repos", "--dry-run", "-vv")
            self.assertEqual(status, 0)
            self.assertIn(f"LOAF_TERMINAL_BUILD_APT_REPOSITORY_DIR={project / 'mirror'}", output)
            self.assertNotIn("LOAF_TERMINAL_BUILD_APT_SOURCE_FORMAT", output)
            # Serving applies the repository with its own source file, also without apt_source_file.
            (project / config.TERMINAL_SECRET).write_text("k" * 32)
            status, output, _ = invoke("run", "offline", "--dry-run", "-vv")
            self.assertEqual(status, 0)
            self.assertIn(f"LOAF_TERMINAL_APT_REPOSITORY_DIR={project / 'mirror'}", output)
            self.assertIn("compose.terminal-apt-repository.yml", output)
            self.assertNotIn("compose.terminal-apt-source.yml", output)

    # Starting the terminal mounts the APT source overlay without staging runtime files.
    def test_start_uses_the_terminal_image_without_staging_runtime_scripts(self):
        with TemporaryDirectory() as folder:
            project = Path(folder)
            source = project / "mirror.list"
            source.write_text("deb https://mirror.invalid/debian trixie main\n")
            compose = cli.Compose(project, files=[DATA / "compose.yml"], settings=config.Settings(
                terminal_server_enabled=True, terminal_server_apt_source_file=source))
            step = cli.Step(("terminal",), ("up", "-d", "terminal-server"))
            variables = compose.variables(step)

            # Execute must reference the source overlay and leave the project untouched.
            with patch.object(compose, "variables", return_value=variables), patch("loaf.cli.subprocess.run") as run:
                compose.execute(step)
            self.assertIn(str(DATA / "compose.terminal-apt-source.yml"), run.call_args.args[0])
            self.assertEqual(list(project.iterdir()), [source])

    # Verbose preview and execution must not reveal credentials embedded in an APT source.
    def test_verbose_apt_build_keeps_source_text_out_of_preview_and_execution(self):
        with TemporaryDirectory() as folder:
            project = Path(folder)
            source = project / "mirror.list"
            secret = "audit-private-mirror-marker"
            # CodeQL py/clear-text-storage-sensitive-data: a marker in a temporary
            # APT source fixture, used to prove it stays out of verbose output.
            source.write_text(f"deb https://user:{secret}@mirror.invalid/debian trixie main\n")

            settings = config.Settings(terminal_server_enabled=True, terminal_server_apt_source_file=source)
            compose = cli.Compose(project, settings=settings, build_apt_sources=True, verbose=2)
            step = cli.Step(("terminal",), ("build", "terminal-server"))
            variables = compose.variables(step)

            # The source path may appear, but never its credential text.
            with patch.object(compose, "variables", return_value=variables), patch("loaf.cli.subprocess.run") as run, \
                    redirect_stdout(io.StringIO()) as stdout:
                compose.preview(step)
                compose.execute(step)
            self.assertNotIn(secret, stdout.getvalue())
            self.assertIn(str(source), stdout.getvalue())
            self.assertEqual(run.call_args.kwargs["env"]["LOAF_TERMINAL_BUILD_APT_SOURCE"], source.read_text())

    # Valid keys are returned byte-for-byte; invalid cases raise a config error.
    def test_terminal_key_format_preserves_the_file_bytes(self):
        with TemporaryDirectory() as folder:
            key = Path(folder) / "terminal.key"
            for label, contents, valid in KEY_FORMAT_CASES:
                with self.subTest(label=label):
                    key.write_bytes(contents)
                    if valid:
                        self.assertEqual(config.read_terminal_secret(key), contents)
                    else:
                        with self.assertRaises(config.ConfigError):
                            config.read_terminal_secret(key)


# Docker-free provisioner tests that need aiohttp for the app and WebSocket clients.
@unittest.skipUnless(ClientSession, "Install aiohttp to run the Docker-free provisioner tests.")
class ProvisionerTests(unittest.IsolatedAsyncioTestCase):
    # Load a fresh provisioner module and a random container credential per test.
    async def asyncSetUp(self):
        self.module = load_component("provisioner")
        self.secret = secrets.token_urlsafe(32)

    # The provisioner accepts the launcher's key format but strips the line ending.
    def test_provisioner_accepts_the_same_key_format_as_the_launcher(self):
        with TemporaryDirectory() as folder:
            key = Path(folder) / "terminal.key"
            for label, contents, valid in KEY_FORMAT_CASES:
                with self.subTest(label=label):
                    key.write_bytes(contents)
                    if valid:
                        self.assertEqual(self.module.read_terminal_key(key), contents.rstrip(b"\r\n").decode("ascii"))
                    else:
                        with self.assertRaises(ValueError):
                            self.module.read_terminal_key(key)

    # Discovery, proxying and WebSockets use the verified identity and container credential.
    async def test_discovery_and_streams_use_verified_identity_and_container_credential(self):
        module = self.module

        # A loop bound by the OS provides the backend's ephemeral port.
        try:
            with sockets.socket() as listener:
                listener.bind(("127.0.0.1", 0))
        except PermissionError as exc:
            self.skipTest(f"Loopback sockets unavailable: {exc}")

        # Echo identity, session and request data, and handle WebSocket auth.
        async def backend(request):
            self.assertEqual(request.headers.get("Authorization"), "Bearer container-only")
            socket = web.WebSocketResponse()
            if socket.can_prepare(request).ok:
                await socket.prepare(request)
                hello = await socket.receive_json()
                await socket.send_json({"identity": request.headers["X-User-Id"], **hello})
                await socket.close()
                return socket
            return web.json_response({
                "user": request.headers["X-User-Id"], "session": request.headers.get("X-Session-Id"),
                "path": request.path, "body": await request.text(), "query": dict(request.query),
                "cwd": "/home/user/project",
            })

        upstream = web.Application()
        upstream.router.add_route("*", "/{path:.*}", backend)

        # Replace workspace leases with a direct connection to the backend server.
        async with TestServer(upstream) as runner, ClientSession() as proxy_client:
            class Workspaces(module.Workspaces):
                def __init__(self):
                    self.client = proxy_client
                    self.directories = {}
                    self.leases = []
                    self.package_source = True
                    self.command_wait = 30
                    self.tool_palette = "standard"
                    self.root = True

                # Record every lease and point the workspace at the test backend.
                @asynccontextmanager
                async def lease(self, user, session=""):
                    self.leases.append((user, session))
                    workspace = module.Workspace("container", "network", runner.host, "container-only")
                    with patch.object(module, "PORT", runner.port):
                        yield workspace

                # A pending future keeps the background sweep from doing anything.
                async def sweep(self):
                    await asyncio.Future()

                async def close(self):
                    pass

            manager = Workspaces()

            # A minimal Open Terminal schema exercises path filtering and wait defaults.
            wait = {"name": "wait", "in": "query", "description": "Null returns at once.",
                    "schema": {"description": "Null returns at once."}}
            metadata = {"config": {"features": {"terminal": True, "system": False}}, "schema": {"paths": {
                "/execute": {"get": {"operationId": "list_processes"},
                             "post": {"operationId": "run_command", "description": "Execute in the background.",
                                      "parameters": [dict(wait, schema=dict(wait["schema"]))]}}, "/agents": {},
                "/execute/{process_id}/status": {"get": {"operationId": "get_process_status", "parameters": [wait]}},
                "/files/list": {"get": {"operationId": "list_files"}},
                "/files/read": {"get": {"operationId": "read_file"}},
                "/files/write": {"post": {"operationId": "write_file"}},
                "/files/replace": {"post": {"operationId": "replace_file_content"}},
                "/files/glob": {"get": {"operationId": "glob_search"}},
                "/files/grep": {"get": {"operationId": "grep_search"}},
                "/api/terminals/user/output": {"get": {"operationId": "read_user_terminal"}},
                "/api/v1/terminals/templates": {},
            }}}

            # The reduced palette keeps only command and output operations.
            reduced = module.tool_schema(metadata["schema"]["paths"], 30, palette="reduced")
            self.assertEqual(set(reduced), {"/execute", "/execute/{process_id}/status", "/api/terminals/user/output"})
            self.assertEqual(set(reduced["/execute"]), {"post"})

            # Headers combine the provisioner credential with a WebUI identity.
            headers = {"Authorization": "Bearer " + self.secret}
            identity = {"X-User-Id": "account-a", "X-Session-Id": "chat-a"}
            authorized = {**headers, **identity}
            async with TestClient(TestServer(module.application(manager, self.secret, metadata))) as client:
                async with client.get("/api/config", headers=headers) as result:
                    self.assertEqual((await result.json())["features"],
                                     {"terminal": True, "agents": False, "system": True})
                async with client.get("/openapi.json", headers=headers) as result:
                    paths = (await result.json())["paths"]
                # Model tools keep Open Terminal's own paths; the chat's single container serves them.
                self.assertEqual(set(paths), {"/execute", "/execute/{process_id}/status", "/api/terminals/user/output",
                                              "/files/list", "/files/read", "/files/write", "/files/replace",
                                              "/files/glob", "/files/grep"})
                self.assertEqual(set(paths["/execute"]), {"get", "post"})
                description = paths["/execute"]["post"]["description"]
                self.assertEqual(description, module.command_description(30))
                for operation in (paths["/execute"]["post"], paths["/execute/{process_id}/status"]["get"]):
                    [parameter] = operation["parameters"]
                    self.assertEqual(parameter["description"], parameter["schema"]["description"])
                    self.assertTrue(parameter["description"].endswith("Leave it out to wait 30."), parameter)
                # Open WebUI fetches the system prompt with a short timeout; it needs no container.
                async with client.get("/system", headers=headers) as result:
                    self.assertEqual(await result.json(), {"prompt": module.system_prompt(True)})
                async with client.get("/system") as result:
                    self.assertEqual(result.status, 401)
                for path, info, status in (("/execute", {}, 401), ("/execute", headers, 403),
                                           ("/api/v1/terminals/templates", headers, 404),
                                           ("/agents", authorized, 404), ("/agent/execute", authorized, 404)):
                    async with client.get(path, headers=info) as result:
                        self.assertEqual(result.status, status, path)
                self.assertEqual(manager.leases, [])

                async with client.post("/files/upload", headers=authorized,
                                       params={"file": "hello + world"}, data="hello") as result:
                    reply = await result.json()
                self.assertEqual((reply["user"], reply["session"], reply["path"], reply["body"], reply["query"]),
                                 ("account-a", "chat-a", "/files/upload", "hello", {"file": "hello + world"}))
                async with client.post("/files/cwd", headers=authorized, json={"path": "/home/user/project"}):
                    pass
                self.assertEqual(manager.directories,
                                 {module.account_workspace_key("account-a", "chat-a"): "/home/user/project"})
                # Package commands reach the container unchanged.
                command = {"command": "sudo apt-get update && apt-get install -y curl"}
                async with client.post("/execute", headers=authorized, json=command) as result:
                    reply = await result.json()
                self.assertEqual((reply["path"], json.loads(reply["body"])), ("/execute", command))
                # A command without a wait waits the configured time, so its output comes in the same tool call.
                self.assertEqual(reply["query"], {"wait": "30"})
                async with client.post("/execute", headers=authorized, json=command, params={"wait": "5"}) as result:
                    self.assertEqual((await result.json())["query"], {"wait": "5"})
                async with client.get("/execute/20261128-1200-abc/status", headers=authorized,
                                      params={"offset": "2"}) as result:
                    self.assertEqual((await result.json())["query"], {"offset": "2", "wait": "30"})
                async with client.get("/execute", headers=authorized) as result:
                    self.assertEqual((await result.json())["query"], {})
                self.assertEqual(manager.leases, [("account-a", "chat-a")] * 6)

                # A bad WebSocket token closes the socket; the real one is replaced by the container credential.
                async with client.ws_connect("/api/terminals/session", headers=identity) as socket:
                    await socket.send_json({"type": "auth", "token": "bad"})
                    self.assertEqual((await socket.receive()).type, WSMsgType.CLOSE)
                self.assertEqual(len(manager.leases), 6)
                async with client.ws_connect("/api/terminals/session", headers=identity) as socket:
                    await socket.send_json({"type": "auth", "token": self.secret})
                    self.assertEqual(await socket.receive_json(), {
                        "type": "auth", "token": "container-only", "chat_id": "chat-a", "identity": "account-a",
                    })
                self.assertEqual(manager.leases[-1], ("account-a", "chat-a"))

    # Concurrent leases reuse a container per account, and idle cleanup never stops busy work.
    async def test_concurrent_requests_reuse_containers_and_idle_cleanup_keeps_active_jobs(self):
        module = self.module
        policy = module.Policy("test-project", 1, 256, 2, 5, 1, "local", {})
        docker = AsyncMock()

        closed = []

        # Report one shell per request and record container deletions.
        class HealthyClient:
            @asynccontextmanager
            async def get(self, url, **kwargs):
                class Response:
                    status = 200

                    async def json(self):
                        # Open Terminal lists the shells of the account and chat named in the headers.
                        return [{"id": f"shell-{kwargs['headers']['X-User-Id']}", "pid": 7}]
                await asyncio.sleep(0)
                yield Response()

            @asynccontextmanager
            async def delete(self, url, **kwargs):
                closed.append((url.path, kwargs["headers"]["X-User-Id"], kwargs["headers"]["Authorization"]))
                yield None

        # Fake container creation and parking while keeping the real lease logic.
        manager = module.Workspaces(policy, docker, HealthyClient(), "provisioner", "image", None)
        first = module.Workspace("a", "a-net", "127.0.0.1", "key-a")
        second = module.Workspace("b", "b-net", "127.0.0.1", "key-b")
        third = module.Workspace("c", "c-net", "127.0.0.1", "key-c")
        manager.open = AsyncMock(side_effect=[first, second, third])
        manager.park = AsyncMock()

        # Lease through the real path and yield so requests interleave.
        async def open_workspace(user):
            async with manager.lease(user) as workspace:
                await asyncio.sleep(0)
                return workspace

        # Two requests for A share one workspace; B gets its own.
        a, again, b = await asyncio.gather(open_workspace("A"), open_workspace("A"), open_workspace("B"))
        self.assertIs(a, again)
        self.assertIsNot(a, b)
        self.assertEqual(manager.open.await_count, 2)

        # Age the first two workspaces and give the process probes their answers.
        first.used = second.used = monotonic() - 6
        docker.call.side_effect = [
            {"Processes": [["1"], ["2"], ["3"]]},
            {"Processes": [["1"], ["2"]]},
            {"Processes": [["1"], ["2"], ["3"]]},
            {"Processes": [["1"], ["2"]]},
        ]
        # A full slot list stops one idle container; a busy one keeps running.
        self.assertIs(await open_workspace("C"), third)
        manager.park.assert_awaited_once_with(module.account_key("B"), "b")
        # Idle workspaces close their disconnected shells before the processes are counted.
        self.assertEqual(closed, [("/api/terminals/shell-A", "A", "Bearer key-a"),
                                  ("/api/terminals/shell-B", "B", "Bearer key-b")])
        self.assertEqual(list(manager.active.values()), [first, third])
        with self.assertRaises(web.HTTPServiceUnavailable):
            await open_workspace("D")

        # Reaping releases A's idle workspace and keeps the busy one.
        await manager.reap_idle()
        manager.park.assert_awaited_with(module.account_key("A"), "a")
        self.assertEqual(list(manager.active.values()), [third])
        # A container recovered after a restart has no known account and keeps the process count alone.
        closed.clear()
        recovered = module.Workspace("r", "r-net", "127.0.0.1", "key-r")
        recovered.used = monotonic() - 6
        docker.call.side_effect = [{"Processes": [["1"], ["2"]]}]
        self.assertTrue(await manager.idle(recovered))
        self.assertEqual(closed, [])

    # Root mode drops capabilities, mounts only the account subpath and has no published ports.
    def test_container_runs_as_root_with_only_the_account_folder(self):
        module = self.module
        policy = module.Policy("test-project", 2, 512, 2, 5, 1, "local", {}, "isolated")
        manager = module.Workspaces(policy, None, None, "provisioner", "pinned-image-id", None)
        owner_key = module.account_key("account")
        key = module.workspace_key(owner_key, "chat-1")
        labels = policy.container_labels(key, owner_key, "chat-1", manager.revision)
        spec = manager.container_spec("network", labels, "container-only", owner_key, "chat-1")

        # The container is root in the account home and receives only required environment values.
        self.assertEqual((spec["Image"], spec["User"], spec["WorkingDir"]), ("pinned-image-id", "0:0", "/home/user"))
        for variable in ("HOME=/home/user", "OPEN_TERMINAL_START_DIR=/home/user", "OPEN_TERMINAL_FILE_BROWSER_ROOT=/home",
                         "OPEN_TERMINAL_API_KEY=container-only", "DEBIAN_FRONTEND=noninteractive"):
            self.assertIn(variable, spec["Env"])

        # Isolation, capabilities and mounts are restricted to the account subpath.
        host = spec["HostConfig"]
        self.assertEqual(host["Mounts"], [{"Type": "volume", "Source": policy.users_volume, "Target": "/home/user",
                                           "VolumeOptions": {"Subpath": owner_key}}])
        self.assertNotIn("ReadonlyRootfs", host)
        self.assertEqual((host["CapDrop"], host["CapAdd"], host["SecurityOpt"]),
                         (["ALL"], list(module.ROOT_CAPABILITIES), ["no-new-privileges:true"]))
        self.assertEqual((host["NetworkMode"], host["Dns"]), ("network", ["127.0.0.1"]))
        self.assertEqual(set(host["Tmpfs"]), {"/tmp"})
        self.assertNotIn("PortBindings", host)

        # Outbound access uses Docker's resolver; a local repository is mounted read-only.
        outbound = module.Policy("test-project", 2, 512, 2, 5, 1, "local", {})
        workspaces = module.Workspaces(outbound, None, None, "provisioner", "image", None, repository="/srv/repo")
        host = workspaces.container_spec("network", labels, "key", owner_key, "chat-1")["HostConfig"]
        self.assertNotIn("Dns", host)
        self.assertEqual(host["Mounts"][-1], {"Type": "bind", "Source": "/srv/repo",
                                             "Target": "/run/loaf-apt/repository", "ReadOnly": True})
        self.assertEqual(workspaces.expected_networks("network"), {"network", outbound.access_network})
        self.assertNotEqual(workspaces.revision, manager.revision)

        # Ownership needs the deployment, the container name and a matching chat key.
        names = ["/" + policy.asset_name(key)]
        self.assertEqual(policy.container_identity(labels, names), (key, "chat-1"))
        self.assertEqual(policy.container_identity(policy.container_labels(owner_key, owner_key, "", "r"),
                                                   ["/" + policy.asset_name(owner_key)]), (owner_key, ""))
        self.assertIsNone(policy.container_identity(labels, ["/" + policy.asset_name(owner_key)]))
        self.assertIsNone(policy.container_identity({**labels, module.CHAT_ID: "chat-2"}, names))
        self.assertIsNone(policy.container_identity({**labels, module.PROJECT: "other"}, names))

    # Active content types are sandboxed and every proxied response forbids sniffing.
    def test_proxied_responses_sandbox_active_types_and_never_sniff(self):
        module = self.module

        # Minimal response object exposing the headers and content type the proxy reads.
        class Response:
            def __init__(self, content_type):
                self.headers = {"Content-Type": content_type} if content_type else {}
                self.content_type = (content_type or "application/octet-stream").split(";")[0]

        # Only active document types get the sandbox policy.
        for content_type, sandboxed in (
            ("text/html; charset=utf-8", True), ("application/xhtml+xml", True), ("image/svg+xml", True),
            ("application/xml", True), ("application/xslt+xml", True), ("application/rdf+xml", True),
            ("text/javascript", True), ("image/png", False), ("application/pdf", False),
            ("text/plain; charset=utf-8", False), ("application/json", False), ("video/mp4", False), (None, False),
        ):
            with self.subTest(content_type=content_type):
                headers = module.browser_headers(Response(content_type))
                self.assertEqual(headers.get("Content-Security-Policy") == module.SANDBOX_POLICY, sandboxed)
                self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(headers["Content-Type"], content_type or "application/octet-stream")

    # Account users get a sanitized Linux name and sudo, replacing the root-only mode.
    def test_account_users_get_their_open_webui_name_and_sudo_instead_of_root(self):
        module = self.module

        # Names fall back to a placeholder when they are empty or non-ASCII.
        for candidates, name in (
            (("Jane.Doe", "Jane", "jane@example.com"), "jane-doe"), ((None, "Zoë Müller", None), "zoe-muller"),
            (("", "", "Ops+Team@example.com"), "ops-team"), (("1984", "管理者", ""), "user"),
            (("x" * 40,), "x" * 32), ((), "user"),
        ):
            with self.subTest(candidates=candidates):
                self.assertEqual(module.linux_user_name(*candidates), name)

        # The non-root mode passes the user name and must allow sudo's setuid bit.
        policy = module.Policy("test-project", 2, 512, 2, 5, 1, "local", {})
        self.assertFalse(policy.root)
        manager = module.Workspaces(policy, None, None, "provisioner", "image", None)
        owner_key = module.account_key("account")
        labels = policy.container_labels(owner_key, owner_key, "", manager.revision)
        spec = manager.container_spec("network", labels, "key", owner_key, "", account="jane-doe")
        self.assertIn("LOAF_TERMINAL_USER=jane-doe", spec["Env"])
        # sudo is setuid, which no-new-privileges would block.
        self.assertEqual(spec["HostConfig"]["SecurityOpt"], [])
        self.assertIn("sudo apt", module.system_prompt(True, root=False))

        root = module.Workspaces(module.Policy("test-project", 2, 512, 2, 5, 1, "local", {}, root=True),
                                 None, None, "provisioner", "image", None)
        # Switching the mode replaces the containers, which keep the account's files.
        self.assertNotEqual(root.revision, manager.revision)

    # Each account has a slot limit below the deployment-wide total.
    async def test_each_account_has_its_own_slot_limit_below_the_total(self):
        module = self.module
        policy = module.Policy("test-project", 1, 256, 3, 5, 1, "local", {}, per_account=2)
        manager = module.Workspaces(policy, AsyncMock(), None, "provisioner", "image", None)
        manager.idle = AsyncMock(return_value=False)
        manager.park = AsyncMock()

        # Fill A's two slots and B's only slot, while the total has room for three.
        for user, session in (("A", ""), ("A", "local:1"), ("B", "")):
            owner_key = module.account_key(user)
            key = module.workspace_key(owner_key, session)
            self.assertTrue(manager.has_slot(key, owner_key))
            manager.active[key] = module.Workspace(key, "net", "127.0.0.1", "credential", owner_key=owner_key)

        # A new slot for A is refused, while A's running containers keep theirs.
        owner_a = module.account_key("A")
        self.assertFalse(manager.has_slot(module.workspace_key(owner_a, "local:2"), owner_a))
        # Its running containers keep their slots.
        self.assertTrue(manager.has_slot(module.workspace_key(owner_a, "local:1"), owner_a))

        # C is refused because the deployment total is full.
        owner_c = module.account_key("C")
        self.assertFalse(manager.has_slot(owner_c, owner_c))
        manager.check_chat = AsyncMock()
        for user, message in (("A", "This account already uses 2 terminal workspaces"),
                              ("C", "All terminal workspace slots are in use")):
            with self.subTest(user=user), self.assertRaises(web.HTTPServiceUnavailable) as refused:
                async with manager.lease(user, "local:3"):
                    pass
            self.assertIn(message, refused.exception.text)

        # A busy account first gives up one of its own idle containers.
        manager.idle = AsyncMock(side_effect=lambda workspace, minimum=None: workspace.owner_key == owner_a)
        await manager.reclaim_idle(one=True, owner_key=owner_a)
        self.assertEqual(manager.account_slots(owner_a), 1)
        self.assertEqual(manager.account_slots(module.account_key("B")), 1)

    # An account at its limit replaces its least recently used idle workspace immediately.
    async def test_an_account_at_its_limit_takes_its_least_recently_used_quiet_slot_at_once(self):
        # Open WebUI's folder menu reports only "Failed to save recent folders" when the draft cannot start.
        module = self.module

        policy = module.Policy("test-project", 1, 256, 3, 900, 1, "local", {}, per_account=2)
        manager = module.Workspaces(policy, AsyncMock(), None, "provisioner", "image", None)
        manager.check_chat = AsyncMock()
        manager.park = AsyncMock()
        manager.close_terminals = AsyncMock()
        manager.docker.call = AsyncMock(return_value={"Processes": [["1"], ["7"]]})
        owner_a, owner_b = module.account_key("A"), module.account_key("B")
        now = module.monotonic()
        older, newer, other = (module.workspace_key(owner_a, "chat-1"), module.workspace_key(owner_a, "chat-2"),
                               owner_b)

        # The quiet container with the oldest use time is the replacement candidate.
        for key, owner_key, used in ((newer, owner_a, now - 5), (older, owner_a, now - 30), (other, owner_b, now - 60)):
            manager.active[key] = module.Workspace(key, "net", "127.0.0.1", key, owner_key=owner_key, used=used)
        manager.open = AsyncMock(side_effect=lambda key, *args: module.Workspace(key, "net", "127.0.0.1", "c",
                                                                                 owner_key=owner_a))
        manager.apply_directory = AsyncMock()
        health = MagicMock()
        health.__aenter__.return_value.status = 200
        manager.client = MagicMock()
        manager.client.get.return_value = health

        # Leasing A again replaces the least recently used idle workspace.
        async with manager.lease("A"):
            pass
        manager.park.assert_awaited_once_with(older, older)
        self.assertNotIn(older, manager.active)
        self.assertIn(newer, manager.active)
        self.assertIn(other, manager.active)

        # A container with running work keeps its slot: the account's next request is refused.
        manager.docker.call = AsyncMock(return_value={"Processes": [["1"], ["7"], ["9"]]})
        with self.assertRaises(web.HTTPServiceUnavailable) as refused:
            async with manager.lease("A", "chat-3"):
                pass
        self.assertIn("This account already uses 2 terminal workspaces", refused.exception.text)

    # Deleting accounts removes their draft containers and home folders, but not kept accounts.
    async def test_deleted_accounts_lose_their_draft_containers_and_folders(self):
        module = self.module
        policy = module.Policy("test-project", 1, 256, 4, 5, 1, "local", {})
        kept, deleted = module.account_key("kept"), module.account_key("deleted")
        chats = AsyncMock()
        manager = module.Workspaces(policy, AsyncMock(), None, "provisioner", "image", chats)
        manager.owned_containers = AsyncMock(return_value=[
            (kept, "", "kept-draft"), (deleted, "", "deleted-draft"),
            (module.workspace_key(deleted, "chat"), "chat", "deleted-chat"),
        ])
        manager.discard = AsyncMock()
        manager.run_helper = AsyncMock(side_effect=lambda *command, logs=False:
                                       f"{kept}\n{deleted}\nlost+found\n" if logs else "")

        # Without a usable account list, nothing is deleted.
        for accounts in (None, set()):
            chats.accounts = AsyncMock(return_value=accounts)
            await manager.reap_deleted_accounts()
            manager.discard.assert_not_awaited()
            manager.run_helper.assert_not_awaited()

        # With the kept account known, only the deleted account is cleaned up.
        chats.accounts = AsyncMock(return_value={kept})
        await manager.reap_deleted_accounts()
        # Chat containers go with their chats.
        manager.discard.assert_awaited_once_with(deleted, "deleted-draft")
        manager.run_helper.assert_awaited_with("rm", "-rf", "--one-file-system", "--", f"/users/{deleted}")
        self.assertEqual(manager.run_helper.await_count, 2)

    # Model guidance names the terminal tools and states whether APT can reach a source.
    def test_model_guidance_names_the_tool_and_whether_apt_can_reach_a_source(self):
        module = self.module

        # The launcher writes a source for the repository, so a repository is a package source on its own.
        for network, repository, custom_source, keep_defaults, package_source in (
            ("isolated", None, True, False, False), ("isolated", "/srv/repo", False, False, True),
            ("host", None, False, True, False), ("host", None, True, False, True),
            ("local", None, False, False, False), ("local", None, True, False, True),
            ("local", "/srv/repo", False, False, True), ("local", None, False, True, True),
        ):
            with self.subTest(network=network, repository=repository, custom_source=custom_source,
                              keep_defaults=keep_defaults):
                policy = module.Policy("p", 1, 256, 2, 5, 1, "local", {}, network,
                                       apt_keep_default_sources=keep_defaults)
                manager = module.Workspaces(policy, None, None, "provisioner", "image", None, repository=repository,
                                            configured_apt_source=custom_source)
                self.assertEqual(manager.package_source, package_source)

        # Both prompts list the same working rules and stay short.
        available, unavailable = module.system_prompt(True), module.system_prompt(False)
        for prompt in (available, unavailable):
            for instruction in ("Do the requested work with the terminal tools", "list_files for folders",
                                "glob_search for names", "grep_search for text", "read_file to inspect a file",
                                "write_file for new files or full rewrites", "replace_file_content for targeted edits",
                                "run_command for builds, tests, and other shell work"):
                self.assertIn(instruction, prompt)
            self.assertIn("/home/chat is deleted with the chat; keep lasting files in /home/user.", prompt)
            self.assertIn("Answer general questions directly.", prompt)
            self.assertLess(len(prompt), 700)

        # The package-source state changes the APT instruction.
        self.assertIn("apt update, then apt install PACKAGE", available)
        self.assertIn("No package source is reachable; use the installed programs.", unavailable)

        # The reduced palette replaces file tools with shell commands.
        reduced = module.system_prompt(True, palette="reduced")
        self.assertIn("run_command runs shell commands for file work", reduced)
        self.assertNotIn("replace_file_content", reduced)

        # The description follows the configured wait, including the no-wait case.
        for wait, text in ((120, "still running after 120 seconds returns status running"),
                           (0, "It returns at once with the command's id")):
            description = module.command_description(wait)
            self.assertIn(text, description)
            self.assertIn("never ask the user to run them", description)
            self.assertNotIn("background", description)

        # Only command requests without a wait get the configured one.
        query = {"tail": "5"}
        self.assertEqual(dict(module.default_wait("POST", "/execute", query, 60)), {"tail": "5", "wait": "60"})
        self.assertEqual(query, {"tail": "5"})
        for method, path, query, wait in (("POST", "/execute", {"wait": "0"}, 60), ("POST", "/execute", {}, 0),
                                          ("GET", "/execute", {}, 60), ("POST", "/files/write", {}, 60),
                                          ("GET", "/execute/a/b/status", {}, 60)):
            with self.subTest(method=method, path=path, query=query, wait=wait):
                self.assertIs(module.default_wait(method, path, query, wait), query)

    # Policy loading accepts only the documented network, palette, wait and root values.
    def test_policy_reads_the_network_access(self):
        module = self.module
        env = {"LOAF_TERMINAL_CPUS": "1", "LOAF_TERMINAL_MEMORY_MIB": "256", "LOAF_TERMINAL_MAX_WORKSPACES": "2",
               "LOAF_TERMINAL_IDLE_SECONDS": "5", "LOAF_TERMINAL_COMMAND_SECONDS": "1",
               "LOAF_TERMINAL_VOLUME_DRIVER": "local"}

        # Defaults apply when the optional settings are absent.
        default = module.Policy.load("p", env, bridge_options={})
        self.assertEqual(default.network, "local")
        self.assertEqual(default.tool_palette, "standard")
        self.assertFalse(default.apt_keep_default_sources)

        # The three supported network modes round-trip; others are rejected.
        for mode in ("isolated", "host", "local"):
            policy = module.Policy.load("p", {**env, "LOAF_TERMINAL_NETWORK": mode}, bridge_options={})
            self.assertEqual(policy.network, mode)
        for mode in ("connected", "internet"):
            with self.assertRaisesRegex(ValueError, "isolated, host or local"):
                module.Policy.load("p", {**env, "LOAF_TERMINAL_NETWORK": mode}, bridge_options={})

        # Boolean APT and palette settings accept only their documented values.
        key = "LOAF_TERMINAL_APT_KEEP_DEFAULT_SOURCES"
        self.assertTrue(module.Policy.load("p", {**env, key: "true"}, bridge_options={}).apt_keep_default_sources)
        with self.assertRaisesRegex(ValueError, "must be true or false"):
            module.Policy.load("p", {**env, key: "unknown"}, bridge_options={})
        key = "LOAF_TERMINAL_TOOL_PALETTE"
        self.assertEqual(module.Policy.load("p", {**env, key: "reduced"}, bridge_options={}).tool_palette, "reduced")
        with self.assertRaisesRegex(ValueError, "standard or reduced"):
            module.Policy.load("p", {**env, key: "unknown"}, bridge_options={})

        # The command wait is bounded from 0 to 240 seconds.
        self.assertEqual(module.Policy.load("p", env, bridge_options={}).command_wait, 0)
        self.assertEqual(module.Policy.load("p", {**env, "LOAF_TERMINAL_COMMAND_WAIT_SECONDS": "240"},
                                            bridge_options={}).command_wait, 240)
        with self.assertRaisesRegex(ValueError, "0 to 240 seconds"):
            module.Policy.load("p", {**env, "LOAF_TERMINAL_COMMAND_WAIT_SECONDS": "241"}, bridge_options={})

        # Per-account slots and root mode have safe defaults and reject invalid values.
        self.assertEqual((default.per_account, default.root), (3, False))
        loaded = module.Policy.load("p", {**env, "LOAF_TERMINAL_MAX_WORKSPACES_PER_ACCOUNT": "1",
                                          "LOAF_TERMINAL_ROOT": "true"}, bridge_options={})
        self.assertEqual((loaded.per_account, loaded.root), (1, True))
        for name, value in (("LOAF_TERMINAL_ROOT", "maybe"), ("LOAF_TERMINAL_MAX_WORKSPACES_PER_ACCOUNT", "0")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                module.Policy.load("p", {**env, name: value}, bridge_options={})

    # Inherited APT sources leave out files that runtime settings bind themselves.
    def test_inherited_apt_sources_exclude_runtime_settings(self):
        with TemporaryDirectory() as folder:
            etc = Path(folder)
            (etc / "sources.list.d").mkdir()
            for name in ("sources.list", "sources.list.d/debian.sources", "sources.list.d/loaf-terminal.list",
                         "sources.list.d/apt_source_file.sources", "sources.list.d/apt_repository_dir.list",
                         "sources.list.d/notes.txt"):
                (etc / name).write_text("")

            # The files of the settings stay; a source that an earlier release's build baked in is inherited.
            self.assertEqual(self.module.inherited_apt_sources(etc), [
                str(etc / "sources.list"), str(etc / "sources.list.d/loaf-terminal.list"),
                str(etc / "sources.list.d/debian.sources"),
            ])

    # Workspace mounts bind the selected source and can mask inherited sources with /dev/null.
    def test_workspace_binds_the_source_and_masks_inherited_files(self):
        module = self.module
        source = "/etc/apt/sources.list.d/apt_source_file.list"
        inherited = "/etc/apt/sources.list.d/debian.sources"
        configured = {source: "/project/mirror.list", module.REPOSITORY_SOURCE: "/project/test-repository.list"}
        control = {"Mounts": [{"Destination": target, "Source": path, "Type": "bind", "RW": False}
                              for target, path in configured.items()]}

        # Every combination of source format, repository and keep-defaults produces only read-only mounts.
        with patch.object(module, "inherited_apt_sources", return_value=[inherited]):
            for source_format, repository in ((None, False), ("list", False), (None, True), ("list", True)):
                for keep in (False, True):
                    with self.subTest(source_format=source_format, repository=repository, keep=keep):
                        mounts = module.workspace_apt_mounts(control, source_format, repository=repository,
                                                             hide_inherited=not keep)
                        expected = {}
                        if source_format:
                            expected[source] = configured[source]
                        if repository:
                            expected[module.REPOSITORY_SOURCE] = configured[module.REPOSITORY_SOURCE]
                        if not keep:
                            expected[inherited] = "/dev/null"
                        self.assertEqual({mount["Target"]: mount["Source"] for mount in mounts}, expected)
                        self.assertTrue(all(mount["ReadOnly"] for mount in mounts))

        # A source format without the matching writable control mount is refused.
        with self.assertRaisesRegex(ValueError, "read-only runtime bind mount at " + source):
            module.workspace_apt_mounts({"Mounts": []}, "list")

    # Opening reuses a stopped container unless its runtime format or configuration changed.
    async def test_open_resumes_a_stopped_container_or_recreates_it_after_a_change(self):
        module = self.module
        policy = module.Policy("test-project", 1, 256, 2, 5, 1, "local", {}, "isolated")
        owner_key = module.account_key("account")
        key = module.workspace_key(owner_key, "chat-1")
        name = policy.asset_name(key)
        network = {"Labels": policy.labels(key), "Driver": "bridge", "Internal": True, "EnableIPv6": False,
                   "Options": dict(policy.bridge_options), "Containers": {}}
        docker = FakeDocker()
        manager = module.Workspaces(policy, docker, None, "provisioner", "image", None)
        stopped = {"Id": "stopped", "Name": "/" + name, "NetworkSettings": {"Networks": {}}, "Config": {
            "Labels": policy.container_labels(key, owner_key, "chat-1", manager.revision),
            "Env": ["OPEN_TERMINAL_API_KEY=kept-credential"]}}
        started = {**stopped, "NetworkSettings": {"Networks": {name: {"IPAddress": "10.1.0.2"}}}}
        docker.responses = {
            ("GET", f"/containers/{name}/json"): stopped, ("GET", f"/networks/{name}"): [None, network],
            ("GET", "/networks"): [[], []],
            ("GET", "/containers/stopped/json"): started,
        }

        # A stopped container with the current revision resumes with its saved credential.
        workspace = await manager.open(key, owner_key, "chat-1")
        self.assertEqual((workspace.container, workspace.address, workspace.credential),
                         ("stopped", "10.1.0.2", "kept-credential"))
        self.assertIn(("POST", f"/networks/{name}/connect", {"Container": "stopped"}), docker.calls)
        self.assertIn(("POST", "/containers/stopped/start", None), docker.calls)
        self.assertFalse([call for call in docker.calls if call[1] == "/containers/create"])

        # An older runtime format is not resumed and is reported before any change.
        stopped["Config"]["Labels"][module.REVISION] = "earlier"
        stopped["Config"]["Entrypoint"] = ["/usr/local/bin/python", "/run/loaf-terminal/runner.py"]
        docker.calls.clear()
        with self.assertRaises(web.HTTPServiceUnavailable) as unavailable:
            await manager.open(key, owner_key, "chat-1")
        self.assertIn("previous terminal runtime", unavailable.exception.text)
        self.assertEqual(docker.calls, [("GET", f"/containers/{name}/json", None)])

        # A current-format container from another configuration is replaced.
        stopped["Config"].pop("Entrypoint")
        docker.calls.clear()
        docker.responses.update({
            ("GET", f"/networks/{name}"): [None, None, network], ("POST", "/containers/create"): [
                {"Id": "folder-helper"}, {"Id": "new"}],
            ("POST", "/containers/folder-helper/wait"): {"StatusCode": 0},
            ("GET", "/containers/new/json"): {**started, "Id": "new"},
        })

        # The helper prepares the account folder before the replacement container starts.
        workspace = await manager.open(key, owner_key, "chat-1")
        self.assertEqual(workspace.container, "new")
        self.assertIn(("DELETE", "/containers/stopped", None), docker.calls)
        helper = next(body for method, path, body in docker.calls
                      if path == "/containers/create" and module.HELPER in body["Labels"])
        self.assertEqual(helper["Entrypoint"], ["install", "-d", "-m", "0700", f"/users/{owner_key}"])
        self.assertEqual(helper["HostConfig"]["Mounts"],
                         [{"Type": "volume", "Source": policy.users_volume, "Target": "/users"}])
        self.assertEqual(helper["HostConfig"]["NetworkMode"], "none")
        self.assertIn(("DELETE", "/containers/folder-helper", None), docker.calls)
        self.assertEqual(manager.user_folders, {owner_key})

    # Every workspace bridge takes the first free part of one range, and only a lost race is retried.
    async def test_workspace_bridges_share_one_range(self):
        module = self.module
        policy = module.Policy("test-project", 1, 256, 2, 5, 1, "local", {}, "isolated",
                               subnet=ipaddress.IPv4Network("198.19.0.0/28"))
        manager = module.Workspaces(policy, FakeDocker(), None, "provisioner", "image", None)
        subnets = []

        # Docker that holds the given subnets and refuses to create an overlapping network.
        async def call(method, path, *, body=None, **_):
            if method == "GET":
                return [{"IPAM": {"Config": [{"Subnet": value}]}} for value in subnets] + [
                    {"IPAM": {"Config": None}}, {"IPAM": {"Config": [{"Subnet": "fd00::/64"}]}}]
            [entry] = body["IPAM"]["Config"]
            if refuse:
                subnets.extend(refuse.pop())
                raise module.DockerError(403, "POST networks")
            subnets.append(entry["Subnet"])

        manager.docker.call = call
        refuse = []

        # Create a bridge like a workspace's.
        async def create():
            await manager.create_network(policy.subnet.subnets(new_prefix=module.WORKSPACE_PREFIX), {"Name": "bridge"})

        await create()
        self.assertEqual(subnets, ["198.19.0.0/29"])
        self.assertEqual([str(part) for part in policy.access_subnets()][:2], ["198.19.0.8/29", "198.19.0.0/29"])

        # Another deployment takes the second part between the list and the creation: none is left.
        refuse = [["198.19.0.8/29"]]
        with self.assertRaisesRegex(RuntimeError, "No free subnet"):
            await create()

        # A failure that no overlap explains is reported.
        subnets.pop()
        refuse = [[]]
        with self.assertRaises(module.DockerError):
            await create()

    # Startup recovers running containers, stops saved ones and removes temporary or outdated ones.
    async def test_initialize_recovers_running_stops_saved_and_removes_temporary_containers(self):
        module = self.module
        policy = module.Policy("test-project", 1, 256, 1, 5, 1, "local", {}, "isolated")
        manager = module.Workspaces(policy, FakeDocker(), None, "provisioner", "image", None)
        owner_key = module.account_key("account")
        containers = {}
        for session, running, revision in (("chat-running", True, manager.revision),
                                           ("chat-extra", True, manager.revision),
                                           ("temporary:chat", False, manager.revision),
                                           ("chat-changed", False, "earlier"), ("chat-legacy", True, "earlier"),
                                           ("", False, manager.revision)):
            key = module.workspace_key(owner_key, session)
            labels = policy.container_labels(key, owner_key, session, revision)
            containers[key] = {"Id": session or "draft", "State": {"Running": running}, "Config": {"Labels": labels},
                               "Names": ["/" + policy.asset_name(key)], "Labels": labels}
        legacy = containers[module.workspace_key(owner_key, "chat-legacy")]
        legacy["Config"]["Entrypoint"] = ["/usr/local/bin/python", "/run/loaf-terminal/runner.py"]
        foreign = {**containers[module.workspace_key(owner_key, "chat-running")], "Id": "foreign",
                   "Names": ["/someone-else"]}

        # Serve the container list, networks and per-container inspection from the fixture.
        async def call(method, path, *, params=None, **_):
            if path == "/containers/json":
                return [] if module.HELPER in params["filters"] else [*containers.values(), foreign]
            if path == "/networks":
                return []
            return next(record for record in containers.values() if path == f"/containers/{record['Id']}/json")

        manager.docker.call = call
        manager.ensure_users_volume = AsyncMock()
        manager.recover = AsyncMock(return_value="recovered")
        manager.park = AsyncMock()
        manager.remove = AsyncMock()

        # Initialize must log the legacy case, recover one container and park or remove the rest.
        with self.assertLogs(module.LOG, level="WARNING") as messages:
            await manager.initialize()
        self.assertIn("Preserved older terminal workspace", messages.output[0])
        self.assertEqual(manager.active, {module.workspace_key(owner_key, "chat-running"): "recovered"})
        self.assertEqual(sorted(call.args[1] for call in manager.park.await_args_list),
                         ["chat-extra", "chat-legacy", "draft"])
        self.assertEqual(sorted(call.args[0] for call in manager.remove.await_args_list),
                         ["chat-changed", "temporary:chat"])

    # Reaping deleted chats removes only the containers and workspaces of those chats.
    async def test_deleted_chats_remove_only_their_containers(self):
        module = self.module
        policy = module.Policy("test-project", 1, 256, 4, 5, 1, "local", {})
        owner_key = module.account_key("account")
        keys = {session: module.workspace_key(owner_key, session) for session in ("deleted", "kept", "temporary:x", "")}
        with TemporaryDirectory() as folder:
            database = Path(folder) / "webui.db"
            manager = module.Workspaces(policy, None, None, "provisioner", "image", module.Chats(database))
            manager.owned_containers = AsyncMock(return_value=[
                (key, session, f"container-{session or 'draft'}") for session, key in keys.items()])
            manager.discard = AsyncMock()
            manager.active[keys["deleted"]] = module.Workspace("container-deleted", "network", "127.0.0.1", "key")

            # Without a WebUI database, nothing is discarded.
            with self.assertRaises(sqlite3.OperationalError):
                await manager.reap_deleted_chats()
            manager.discard.assert_not_awaited()
            self.assertFalse(database.exists())

            # With only the kept chat present, the deleted chat's container is discarded.
            with closing(sqlite3.connect(database)) as db, db:
                db.execute("CREATE TABLE chat (id TEXT PRIMARY KEY, user_id TEXT, archived INTEGER)")
                db.execute("INSERT INTO chat VALUES ('kept', 'account', 1)")
            await manager.reap_deleted_chats()
            manager.discard.assert_awaited_once_with(keys["deleted"], "container-deleted")
            self.assertNotIn(keys["deleted"], manager.active)
            with self.assertRaises(web.HTTPNotFound):
                async with manager.lease("someone else", "kept"):
                    self.fail("A different account reached the saved chat's container")

    # Shutdown parks saved chats and removes temporary ones.
    async def test_shutdown_stops_saved_chats_and_removes_temporary_ones(self):
        module = self.module
        policy = module.Policy("test-project", 1, 256, 4, 5, 1, "local", {})
        manager = module.Workspaces(policy, None, None, "provisioner", "image", None)
        manager.active = {"saved": module.Workspace("a", "a-net", "127.0.0.1", "k"),
                          "temporary": module.Workspace("b", "b-net", "127.0.0.1", "k")}
        manager.temporary = {"temporary": 0}
        manager.park, manager.remove = AsyncMock(), AsyncMock()

        await manager.close()

        # The saved workspace is parked and the temporary one is removed.
        manager.park.assert_awaited_once_with("saved", "a")
        manager.remove.assert_awaited_once_with("b", "temporary")
        self.assertEqual(manager.temporary, {})

    # Shared networks disable container-to-container traffic and add the host route where needed.
    async def test_shared_networks_disable_traffic_between_chat_containers(self):
        module = self.module

        # Both shared modes must create the network with the inter-container option disabled.
        for mode in ("local", "host"):
            with self.subTest(mode=mode):
                policy = module.Policy("test-project", 1, 256, 4, 5, 1, "local", {}, mode)
                docker = FakeDocker()
                internal = mode == "host"
                options = {module.INTER_CONTAINER: "false"}
                network = {"Labels": policy.access_labels, "Driver": "bridge", "Internal": internal,
                           "EnableIPv6": False, "Options": options, "IPAM": {"Config": [{"Gateway": "10.9.0.1"}]}}
                query = ("GET", f"/networks/{policy.access_network}")
                docker.responses = {query: [None, network], ("GET", "/networks"): [[]]}
                manager = module.Workspaces(policy, docker, None, "provisioner", "image", None)
                await manager.ensure_access_network()

                # The created network carries the expected isolation and labels.
                _, _, body = docker.calls[2]
                self.assertEqual((body["Internal"], body["Options"], body["Labels"]),
                                 (internal, options, policy.access_labels))
                if internal:
                    spec = manager.container_spec("workspace", {}, "key", "owner", "chat")
                    self.assertEqual(spec["HostConfig"]["ExtraHosts"], ["host.docker.internal:10.9.0.1"])
                    self.assertEqual(spec["HostConfig"]["Dns"], ["127.0.0.1"])

                # An existing network with different options is an isolation mismatch.
                docker.responses[query] = {**network, "Options": {}}
                with self.assertRaisesRegex(RuntimeError, "isolation mismatch"):
                    await manager.ensure_access_network()

    # Connecting to a network requires the exact isolation options selected by the policy.
    async def test_workspace_bridge_requires_the_selected_isolation(self):
        module = self.module
        policy = module.Policy("test-project", 2, 512, 2, 5, 1, "local", {})
        labels = policy.labels("key")
        docker = AsyncMock()
        network = {"Labels": labels, "Driver": "bridge", "Internal": True, "EnableIPv6": False, "Options": {}}
        docker.call.return_value = network

        # The default policy needs IPv4 and refuses a plain internal bridge.
        isolated = module.Workspaces(policy, docker, None, "provisioner", "image", None)
        with self.assertRaisesRegex(RuntimeError, "required isolation"):
            await isolated.connect("workspace", labels)
        docker.call.assert_awaited_once_with("GET", "/networks/workspace")

        # Addressless and gateway variants each satisfy a different policy.
        options = {module.INHIBIT_IPV4: "true"}
        addressless_policy = module.Policy("test-project", 2, 512, 2, 5, 1, "local", {}, bridge_options=options)
        addressless = module.Workspaces(addressless_policy, docker, None, "provisioner", "image", None)
        with self.assertRaisesRegex(RuntimeError, "required isolation"):
            await addressless.connect("workspace", labels)
        network["Options"] = options
        self.assertIs(await addressless.connect("workspace", labels), network)

        # An existing bridge name or a non-internal network does not qualify.
        network["Options"] = {**options, module.BRIDGE_NAME: "existing-bridge"}
        with self.assertRaisesRegex(RuntimeError, "required isolation"):
            await addressless.connect("workspace", labels)
        network.update(Internal=False, Options=options)
        with self.assertRaisesRegex(RuntimeError, "required isolation"):
            await addressless.connect("workspace", labels)
        network.update(Internal=True, Options={module.GATEWAY: "isolated"})
        self.assertIs(await isolated.connect("workspace", labels), network)


# Image selected for Docker-backed terminal tests, overridable for a local build.
TEST_TERMINAL_IMAGE = os.environ.get("LOAF_TEST_TERMINAL_IMAGE", "loaf/open-terminal:latest")
TERMINAL_IMAGE_CHECK = local_image_precondition(
    TEST_TERMINAL_IMAGE,
    "Enable the terminal server and run `loaf build --namespace ''`, or select an image with LOAF_TEST_TERMINAL_IMAGE.",
)


# The serving test runs the provisioner and runner scripts baked into the image.
def check_terminal_scripts():
    """The serving test runs the scripts baked into the image."""
    for name in ("provisioner.py", "runner.py"):
        baked = subprocess.run([
            "docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--entrypoint", "cat",
            TEST_TERMINAL_IMAGE, f"/opt/loaf-terminal/{name}",
        ], capture_output=True, timeout=30)
        if baked.returncode or baked.stdout != (DATA / "docker/terminal-server" / name).read_bytes():
            raise AssertionError(f"{TEST_TERMINAL_IMAGE} lacks this checkout's {name}. Rebuild it with loaf build, "
                                 "or select a current image with LOAF_TEST_TERMINAL_IMAGE.")


# Docker-backed tests for the real terminal image and its chat workspaces.
@unittest.skipUnless(os.environ.get("RUN_TERMINAL_SERVER_TESTS") == "1", "Set RUN_TERMINAL_SERVER_TESTS=1 for terminal-server Docker tests.")
class TerminalServerDockerTests(unittest.TestCase):
    image = TEST_TERMINAL_IMAGE
    preconditions = (
        DOCKER_COMPOSE, DOCKER_ENGINE_26, *PROJECT_IMAGES[1:],
        Precondition("Open Terminal scripts match the checkout", check_terminal_scripts, (TERMINAL_IMAGE_CHECK,)),
    )

    # Run a Python script inside the terminal-server control container.
    @staticmethod
    def run_control_client(project, script, *args, timeout=180):
        return command(["docker", "exec", "-i", f"{project}-terminal-server-1", "/usr/bin/python3", "-", *args],
                       input=script, timeout=timeout)

    # Compose fixture with a fast health check retry count for the test server.
    @staticmethod
    def fixture_compose(project, namespace, settings):
        services = {"terminal-server": {"healthcheck": {"retries": 5}}}
        poll_fixture_health(services)
        override = project / "terminal-test-health.json"
        override.write_text(json.dumps({"services": services}))
        return cli.Compose(project, files=(DATA / "compose.yml", override), namespace=namespace, settings=settings)

    # Remove the chat containers, networks and user volume that the provisioner keeps for later use.
    @staticmethod
    def remove_terminal_assets(project):
        """Remove the chat containers, networks and user volume that the provisioner keeps for later use."""
        label = f"label={transfer.WORKSPACE_PROJECT_LABEL}={project}"
        for kind, listing in (("container", ("ps", "-aq")), ("network", ("network", "ls", "-q")),
                              ("volume", ("volume", "ls", "-q"))):
            names = command(["docker", *listing, "--filter", label]).split()
            if names:
                command(["docker", kind, "rm", *(("--force",) if kind == "container" else ()), *names])

    # Chat containers run as the account user with sudo APT and keep files across restarts.
    def test_chat_containers_run_apt_with_sudo_as_the_account_and_keep_chat_files(self):
        self.bridge_options()
        if not shutil.which("dpkg-deb"):
            self.skipTest("dpkg-deb is required to create the local APT fixture.")

        project_name = f"loaf-test-apt-{uuid4().hex}"
        image = transfer.image_names(project_name, include_terminal=True)[-1]
        webui = f"{project_name}-open-webui"
        command(["docker", "image", "tag", self.image, image])
        self.addCleanup(command, ["docker", "image", "rm", image])
        self.addCleanup(self.remove_terminal_assets, project_name)
        with TemporaryDirectory() as temporary:
            project = Path(temporary)
            key = project / "terminal-server.key"
            key.write_text(secrets.token_urlsafe(32), encoding="utf-8")
            key.chmod(0o600)
            repository = project / "mirror"
            repository.mkdir()
            source = project / "offline.sources"
            source.write_text("Types: deb\nURIs: file:/run/loaf-apt/repository\nSuites: ./\nTrusted: yes\n")
            self.create_apt_repository(project, repository)
            settings = config.Settings(terminal_server_enabled=True, terminal_server_secret_file=key,
                                       terminal_server_apt_source_file=source,
                                       terminal_server_apt_repository_dir=repository)
            compose = self.fixture_compose(project, project_name, settings)

            # Run a terminal-profile Compose command.
            def invoke(*arguments):
                return compose_command(compose, cli.Step(("terminal",), arguments))

            # Execute SQL against the WebUI database volume.
            def seed_database(statement):
                command(["docker", "run", "--rm", "-i", "--pull", "never", "--network", "none",
                         "--mount", f"type=volume,source={webui},target=/db", "--entrypoint", "/usr/bin/python3",
                         image, "-"], input="import sqlite3\nwith sqlite3.connect('/db/webui.db') as db:\n"
                         f"    db.executescript({statement!r})\n")

            # Run assertions in the control container with a small HTTP helper prelude.
            def check(script):
                self.run_control_client(project_name, """\
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

def request(path, body=None, *, chat='first', user='alice', status=200):
    req = Request('http://terminal-server:8000' + path,
                  data=json.dumps(body).encode() if body is not None else None,
                  headers={'Authorization': 'Bearer ' + Path('/run/secrets/terminal-server-key').read_text().strip(),
                           'X-User-Id': user, 'X-Session-Id': chat, 'Content-Type': 'application/json'})
    try:
        with urlopen(req, timeout=120) as response:
            assert response.status == status, (path, response.status)
            return json.load(response)
    except HTTPError as error:
        assert error.code == status, (path, error.code, error.read().decode())

def run(command, *, chat='first', user='alice', exit_code=0):
    result = request('/execute?wait=90', {'command': command}, chat=chat, user=user)
    assert result['exit_code'] == exit_code, result
    return result
""" + script)

            # The workspace label selects all chat containers for this Compose project.
            workspace = f"label={transfer.WORKSPACE_PROJECT_LABEL}={project_name}"
            start = ("up", "-d", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "60", "terminal-server")
            try:
                invoke("create", "--no-build", "terminal-server")
                seed_database("CREATE TABLE chat (id TEXT PRIMARY KEY, user_id TEXT);"
                              "INSERT INTO chat VALUES ('first', 'alice'), ('second', 'alice');"
                              "CREATE TABLE user (id TEXT PRIMARY KEY, username TEXT, name TEXT, email TEXT);"
                              "INSERT INTO user VALUES ('alice', NULL, 'Alice Smith', 'alice@example.com'),"
                              "('bob', 'bob', 'Bob', 'bob@example.com');")
                invoke(*start)
                check("""\
paths = request('/openapi.json')['paths']
assert '/execute' in paths and not any(path.startswith('/agent/') for path in paths), sorted(paths)
# Commands run as a user named after the Open WebUI account, who may run only the APT tools as root.
run('test "$(id -u)" = 1000 && test "$(id -un)" = alice-smith && test "$PWD" = /home/chat && test "$HOME" = /home/user')
run('test "$(ls -A /home | sort | xargs)" = "chat user"')
run('echo personal > /home/user/shared.txt && echo chat > kept.txt')
run('! sudo -n true && ! touch /etc/loaf-test')
# Only the configured source is active, and apt installs without -y or a terminal.
run('sudo apt-get update >/tmp/update.log 2>&1; ! grep -q deb.debian.org /tmp/update.log')
run('sudo apt install loaf-chat-demo </dev/null')
run('test "$(loaf-chat-demo)" = configured')
run('sudo apt-get install -y --reinstall loaf-chat-demo')
run('test -f /home/user/shared.txt && test ! -e /home/chat/kept.txt && ! command -v loaf-chat-demo', chat='second')
run('test "$PWD" = /home/user && test ! -e /home/user/shared.txt', chat='', user='bob')
run('printf temporary > /home/chat/note.txt', chat='temporary:first')
""")
                invoke("stop", "--timeout", "45", "terminal-server")
                # Saved chats and drafts keep their stopped containers; temporary chats end with the server.
                self.assertEqual(command(["docker", "ps", "-q", "--filter", workspace]).strip(), "")
                self.assertEqual(len(command(["docker", "ps", "-aq", "--filter", workspace]).split()), 3)
                invoke(*start)
                check("run('test \"$(loaf-chat-demo)\" = configured && test -f kept.txt')\n"
                      "run('! command -v loaf-chat-demo', chat='second')\n"
                      "run('test ! -e /home/chat/note.txt', chat='temporary:first')\n")
                seed_database("DELETE FROM chat WHERE id = 'first';")
                deadline = monotonic() + 20
                while command(["docker", "ps", "-aq", "--filter", workspace,
                               "--filter", "label=loaf.terminal.chat-id=first"]).strip():
                    self.assertLess(monotonic(), deadline, "Deleted chat's container was not removed")
                    sleep(1)
                check("run('test -f /home/user/shared.txt', chat='second')\n")
            except AssertionError:
                print(invoke("logs", "--no-color", "terminal-server"))
                raise
            finally:
                invoke("down", "--volumes", "--timeout", "45")

    # Build a tiny dependency and demo package repository for APT install checks.
    @staticmethod
    def create_apt_repository(project, repository):
        index = []
        for name in ("loaf-chat-dependency", "loaf-chat-demo"):
            root = project / name
            control = root / "DEBIAN"
            control.mkdir(parents=True)
            metadata = f"Package: {name}\nVersion: 1.0\nArchitecture: all\nMaintainer: Loaf tests\nDescription: Fixture\n"
            if name == "loaf-chat-demo":
                metadata += "Depends: loaf-chat-dependency\n"
                executable = root / "usr/bin" / name
                executable.parent.mkdir(parents=True)
                executable.write_text("#!/bin/sh\ncat /usr/share/loaf-chat-fixture/marker\n")
                executable.chmod(0o755)
            else:
                postinst = control / "postinst"
                postinst.write_text("#!/bin/sh\nset -e\nmkdir -p /usr/share/loaf-chat-fixture\n"
                                    "printf 'configured\\n' > /usr/share/loaf-chat-fixture/marker\n")
                postinst.chmod(0o755)
            (control / "control").write_text(metadata)
            deb = repository / f"{name}_1.0_all.deb"
            command(["dpkg-deb", "--build", "--root-owner-group", str(root), str(deb)])
            payload = deb.read_bytes()
            index.append(metadata + f"Filename: ./{deb.name}\nSize: {len(payload)}\n"
                         f"SHA256: {hashlib.sha256(payload).hexdigest()}\n\n")
        (repository / "Packages.xz").write_bytes(lzma.compress("".join(index).encode()))

    # Request a workspace through the provisioner and return its container ID.
    def open_workspace(self, project, session=""):
        self.run_control_client(project, """\
from pathlib import Path
import sys
from urllib.request import Request, urlopen

key = Path("/run/secrets/terminal-server-key").read_text().strip()
request = Request("http://terminal-server:8000/files/cwd", headers={
    "Authorization": "Bearer " + key, "X-User-Id": "runtime-mirror-test", "X-Session-Id": sys.argv[1],
})
with urlopen(request, timeout=45) as response:
    assert response.status == 200
""", session)

        runner, = command(["docker", "ps", "-q", "--filter",
                           f"label={transfer.WORKSPACE_PROJECT_LABEL}={project}"]).split()
        return runner

    # Local-network workspaces keep the image's APT sources only when explicitly requested.
    def test_local_network_keeps_default_apt_sources_only_when_requested(self):
        self.bridge_options()
        namespace = f"loaf-test-network-{uuid4().hex}"
        image = transfer.image_names(namespace, include_terminal=True)[-1]
        command(["docker", "image", "tag", self.image, image])
        self.addCleanup(command, ["docker", "image", "rm", image])
        self.addCleanup(self.remove_terminal_assets, namespace)
        with TemporaryDirectory() as folder:
            project = Path(folder)
            key = project / "terminal-server.key"
            key.write_text(secrets.token_urlsafe(32))
            key.chmod(0o600)
            source = project / "mirror.list"
            source.write_text("deb http://mirror.invalid/debian trixie main\n")
            compose = cli.Compose(project, namespace=namespace)
            bridge = f"{namespace}-terminal-connected"
            start = cli.Step(("terminal",), ("up", "-d", "--no-build", "--pull", "never", "--wait",
                                             "--wait-timeout", "60", "terminal-server"))
            try:
                # Each mode starts the server, opens a workspace and inspects its networks and APT URIs.
                for keep_defaults in (False, True):
                    with self.subTest(keep_defaults=keep_defaults):
                        settings = config.Settings(terminal_server_enabled=True, terminal_server_secret_file=key,
                                                   terminal_server_apt_source_file=source,
                                                   terminal_server_apt_keep_default_sources=keep_defaults)
                        compose_command(self.fixture_compose(project, namespace, settings), start)
                        runner = self.open_workspace(namespace, f"temporary:{keep_defaults}")
                        details, = json.loads(command(["docker", "inspect", runner]))
                        networks = details["NetworkSettings"]["Networks"]
                        self.assertIn(bridge, networks)
                        self.assertEqual(len(networks), 2)
                        self.assertTrue(networks[bridge]["Gateway"])
                        targets = command(["docker", "exec", runner, "apt-get", "--print-uris", "update"]).splitlines()
                        self.assertTrue(targets)
                        self.assertTrue(any("http://mirror.invalid/debian" in target for target in targets), targets)
                        self.assertEqual(any("http://mirror.invalid/debian" not in target for target in targets),
                                         keep_defaults, targets)
            finally:
                compose_command(compose, cli.Step(("terminal",), ("down", "--volumes", "--timeout", "45")))

    # Host-network workspaces reach a mirror on the Docker host without a default route.
    def test_host_network_reaches_an_apt_mirror_on_the_docker_host_without_a_default_route(self):
        self.bridge_options()
        if not shutil.which("dpkg-deb"):
            self.skipTest("dpkg-deb is required to create the local APT fixture.")
        namespace = f"loaf-test-host-{uuid4().hex}"
        image = transfer.image_names(namespace, include_terminal=True)[-1]
        command(["docker", "image", "tag", self.image, image])
        self.addCleanup(command, ["docker", "image", "rm", image])
        self.addCleanup(self.remove_terminal_assets, namespace)
        with TemporaryDirectory() as folder:
            project = Path(folder)
            key = project / "terminal-server.key"
            key.write_text(secrets.token_urlsafe(32))
            key.chmod(0o600)
            repository = project / "mirror"
            repository.mkdir()
            self.create_apt_repository(project, repository)
            settings = {"terminal_server_enabled": True, "terminal_server_secret_file": key,
                        "terminal_server_network": "host"}
            bridge = f"{namespace}-terminal-host"
            compose = self.fixture_compose(project, namespace, config.Settings(**settings))
            start = cli.Step(("terminal",), ("up", "-d", "--no-build", "--pull", "never", "--wait",
                                             "--wait-timeout", "60", "terminal-server"))
            try:
                # The host bridge must be internal; its gateway hosts the APT mirror.
                compose_command(compose, start)
                details, = json.loads(command(["docker", "network", "inspect", bridge]))
                self.assertTrue(details["Internal"])
                [address] = details["IPAM"]["Config"]
                handler = partial(SimpleHTTPRequestHandler, directory=repository)
                with ThreadingHTTPServer((address["Gateway"], 0), handler) as mirror, ThreadPoolExecutor(1) as executor:
                    executor.submit(mirror.serve_forever)
                    try:
                        # The workspace installs the demo package through host.docker.internal.
                        source = project / "host.list"
                        source.write_text(f"deb [trusted=yes] http://host.docker.internal:{mirror.server_port} ./\n")
                        configured = config.Settings(**settings, terminal_server_apt_source_file=source)
                        compose_command(self.fixture_compose(project, namespace, configured), start)
                        runner = self.open_workspace(namespace, "temporary:host")
                        compose_info, = json.loads(command(["docker", "inspect", runner]))
                        networks = compose_info["NetworkSettings"]["Networks"]
                        self.assertIn(bridge, networks)
                        self.assertEqual(len(networks), 2)
                        routes = command(["docker", "exec", runner, "cat", "/proc/net/route"])
                        self.assertNotIn("00000000", [line.split()[1] for line in routes.splitlines()[1:]])
                        update = command(["docker", "exec", runner, "apt-get", "-o", "APT::Update::Error-Mode=any", "update"])
                        self.assertIn("host.docker.internal", update)
                        command(["docker", "exec", runner, "apt-get", "-y", "install", "loaf-chat-demo"])
                        self.assertEqual(command(["docker", "exec", runner, "loaf-chat-demo"]).strip(), "configured")
                    finally:
                        mirror.shutdown()
            finally:
                compose_command(compose, cli.Step(("terminal",), ("down", "--volumes", "--timeout", "45")))

    # Restart applies changed source and repository settings to newly created chat containers.
    def test_restart_applies_both_apt_settings_to_new_chat_containers(self):
        self.bridge_options()
        name = f"test-apt-restart-{uuid4().hex}"
        namespace = config.namespace(name)
        _, ollama, webui, image = transfer.image_names(namespace, include_terminal=True)
        for original, tag in (("loaf/ollama-offline:latest", ollama), ("loaf/open-webui:latest", webui),
                              (self.image, image)):
            command(["docker", "image", "tag", original, tag])
            self.addCleanup(command, ["docker", "image", "rm", tag])
        self.addCleanup(self.remove_terminal_assets, namespace)
        with TemporaryDirectory() as folder:
            project = Path(folder)
            settings_dir = project / "config"
            settings_dir.mkdir()
            key = settings_dir / "terminal-server.key"
            key.write_text(secrets.token_urlsafe(32))
            key.chmod(0o600)
            with closing(sockets.socket()) as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            uri = "file:/run/loaf-apt/repository"
            (project / "first.list").write_text(f"deb [trusted=yes] {uri} ./\n")
            (project / "second.sources").write_text(f"Types: deb\nURIs: {uri}\nSuites: ./\nEnabled: no\n")
            for name in ("first", "second"):
                repository = project / name
                repository.mkdir()
                (repository / "Packages").write_text("")
                (repository / "marker").write_text(name)

            # Write settings that select one source, repository and network mode.
            def configure(source, repository, network):
                (settings_dir / "config.ini").write_text(
                    f"[webui]\nport = {port}\n[terminal_server]\nenabled = true\nnetwork = {network}\n"
                    f"apt_source_file = {source}\napt_repository_dir = {repository}\napt_keep_default_sources = false\n"
                    "[mcpo]\nenabled = false\n[web_search]\nenabled = false\n[research]\nenabled = false\n"
                    "[login]\nenabled = false\n[vllm]\nenabled = false\n"
                    "[insight.telemetry]\nenabled = false\n[insight.openlit]\nenabled = false\n"
                )

            # Inspect a new workspace's read-only mounts and generated APT source.
            def check_chat(session, source, repository):
                runner = self.open_workspace(namespace, f"temporary:{session}")
                details, = json.loads(command(["docker", "inspect", runner]))
                mounts = {mount["Destination"]: mount for mount in details["Mounts"]}
                apt_sources = "/etc/apt/sources.list.d"
                suffix = Path(source).suffix
                target = f"{apt_sources}/apt_source_file{suffix}"
                self.assertEqual(mounts[target]["Source"], str(project / source))
                self.assertFalse(mounts[target]["RW"])
                self.assertEqual(command(["docker", "exec", runner, "cat", target]), (project / source).read_text())
                other = ".sources" if suffix == ".list" else ".list"
                self.assertNotIn(f"{apt_sources}/apt_source_file{other}", mounts)
                repo_mount = mounts["/run/loaf-apt/repository"]
                self.assertEqual(repo_mount["Source"], str(project / repository))
                self.assertFalse(repo_mount["RW"])
                self.assertEqual(command(["docker", "exec", runner, "cat", "/run/loaf-apt/repository/marker"]),
                                 repository)
                generated = command(["docker", "exec", runner, "cat", f"{apt_sources}/apt_repository_dir.list"])
                self.assertEqual(generated, "# apt_source_file names this repository.\n" if session == "first"
                                 else f"deb [trusted=yes] {uri} ./\n")
                update = command(["docker", "exec", runner, "apt-get", "-o", "APT::Update::Error-Mode=any", "update"])
                self.assertIn(uri, update)
                return runner

            # Run the CLI against this project so the terminal-server picks up new settings.
            loaf = [sys.executable, "-m", "loaf", "--project-dir", folder, "--namespace", config.namespace_name(namespace)]
            compose = cli.Compose(project, namespace=namespace)
            try:
                # The first run uses list format; the restart switches to sources format and local network.
                configure("first.list", "first", "isolated")
                command([*loaf, "run", "offline", "--cpu", "--wait-timeout", "60"])
                first = check_chat("first", "first.list", "first")
                configure("second.sources", "second", "local")
                command([*loaf, "restart", "--wait-timeout", "60"])
                self.assertNotEqual(check_chat("second", "second.sources", "second"), first)
            finally:
                compose_command(compose, cli.Step((*cli.PROFILES, "terminal"), ("down", "--volumes", "--timeout", "45")))

    # Runtime APT sources stay read-only and update without replacing the chat container.
    def test_runtime_apt_source_is_read_only_and_updates_without_replacing_the_container(self):
        self.bridge_options()
        project_name = f"loaf-test-runtime-{uuid4().hex}"
        image = transfer.image_names(project_name, include_terminal=True)[-1]
        command(["docker", "image", "tag", self.image, image])
        self.addCleanup(command, ["docker", "image", "rm", image])
        self.addCleanup(self.remove_terminal_assets, project_name)
        with TemporaryDirectory() as temporary:
            project = Path(temporary)
            key = project / "terminal-server.key"
            key.write_text(secrets.token_urlsafe(32), encoding="utf-8")
            key.chmod(0o600)
            source = project / "offline mirror.sources"
            source.write_text("Types: deb\nURIs: http://first.invalid/debian\nSuites: trixie\nComponents: main\n")
            repository = project / "mirror"
            repository.mkdir()
            (repository / "Packages").touch()
            settings = config.Settings(terminal_server_enabled=True, terminal_server_secret_file=key,
                                       terminal_server_apt_source_file=source,
                                       terminal_server_apt_repository_dir=repository)
            compose = self.fixture_compose(project, project_name, settings)
            apt_target = "/etc/apt/sources.list.d/apt_source_file.sources"

            # Run a terminal-profile Compose command.
            def invoke(*arguments):
                return compose_command(compose, cli.Step(("terminal",), arguments))

            # Inspect the workspace's read-only mount, user and active APT sources.
            def check_workspace():
                runner = self.open_workspace(project_name)
                details, = json.loads(command(["docker", "inspect", runner]))
                mounts = {mount["Destination"]: mount for mount in details["Mounts"]}
                self.assertEqual(mounts[apt_target]["Source"], str(source))
                self.assertFalse(mounts[apt_target]["RW"])
                self.assertFalse(details["HostConfig"]["ReadonlyRootfs"])
                self.assertEqual(details["Config"]["User"], "0:0")
                self.assertEqual(command(["docker", "exec", runner, "/bin/cat", apt_target]), source.read_text())
                # The runtime source replaces the image's own sources, as it does in a build.
                active = command(["docker", "exec", runner, "/bin/sh", "-c",
                                  "cat /etc/apt/sources.list /etc/apt/sources.list.d/* 2>/dev/null | grep '^URIs:'"])
                self.assertEqual(active.splitlines(),
                                 [line for line in source.read_text().splitlines() if line.startswith("URIs:")])
                return runner

            try:
                # Editing or atomically replacing the source file becomes visible without a new workspace.
                start = ("up", "-d", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "60", "terminal-server")
                invoke(*start)
                first = check_workspace()
                command(["docker", "exec", first, "touch", "/home/chat/keep.txt"])
                source.write_text(source.read_text().replace("first.invalid", "live-edit.invalid"))
                self.assertEqual(command(["docker", "exec", first, "/bin/cat", apt_target]), source.read_text())
                replacement = source.with_name("replace.sources")
                replacement.write_text("Types: deb\nURIs: file:/run/loaf-apt/repository\nSuites: ./\nTrusted: yes\n")
                replacement.replace(source)
                # The chat keeps its container, files and packages; its next start binds the replaced file.
                invoke(*start)
                self.assertEqual(check_workspace(), first)
                generated = "/etc/apt/sources.list.d/apt_repository_dir.list"
                self.assertEqual(command(["docker", "exec", first, "cat", generated]),
                                 "# apt_source_file names this repository.\n")
                command(["docker", "exec", first, "test", "-f", "/home/chat/keep.txt"])

                # Rebuilding the provisioner replaces the control container, not the chat workspace.
                control = f"{project_name}-terminal-server-1"
                before = command(["docker", "inspect", "--format", "{{.Id}}", control])
                command(["docker", "build", "--tag", image, "-"], input=f"""\
FROM {self.image}
RUN printf '\\n# Provisioner update fixture\\n' >> /opt/loaf-terminal/provisioner.py
""")

                invoke(*start)
                self.assertNotEqual(command(["docker", "inspect", "--format", "{{.Id}}", control]), before)
                self.assertEqual(check_workspace(), first)
                self.assertFalse((project / ".loaf-terminal-runtime").exists())
            finally:
                invoke("down", "--volumes", "--timeout", "45")

    # A terminal backup restores the terminal image, the user volume and the key.
    def test_terminal_backup_restores_image_user_volume_and_key(self):
        namespace = f"loaf-test-transfer-{uuid4().hex}"
        tags = transfer.image_names(namespace, include_terminal=True)
        users = transfer.terminal_volume(namespace)
        folder_name = "a" * 64
        webui = next(name for name, role in transfer.volume_names(namespace).items() if role == "webui")
        volumes = (webui, users)

        # Register cleanup before tagging, so every created resource is removed.
        for resource, names in (("image", tags), ("volume", volumes)):
            self.addCleanup(subprocess.run, ["docker", resource, "rm", *names],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for tag in tags:
            command(["docker", "image", "tag", self.image, tag])

        # Run a shell command in a throwaway container that mounts the user volume.
        def volume_shell(script):
            return command([
                "docker", "run", "--rm", "--pull", "never", "--network", "none",
                "--mount", f"type=volume,source={users},target=/users,volume-nocopy",
                "--entrypoint", "/bin/sh", tags[-1], "-c", script,
            ])

        # Read the labels that ownership checks rely on.
        def labels():
            details, = json.loads(command(["docker", "volume", "inspect", users]))
            return details["Labels"]

        with TemporaryDirectory() as folder:
            project = Path(folder)
            secret = secrets.token_hex(32).encode() + b"\n"
            key = project / "source.key"
            # CodeQL py/clear-text-storage-sensitive-data: a generated fixture key
            # inside a temporary test project.
            key.write_bytes(secret)
            archive = project / "backup" / "fixture.tar.gz"

            # Seed the user volume, back it up and restore after deleting the images and volumes.
            transfer.create_labeled_volume(project, users, transfer.terminal_volume_labels(namespace), "local", {})
            volume_shell(f"install -d -m 0700 /users/{folder_name} && printf 'persistent work' > /users/{folder_name}/code.c"
                         f" && chown 1000:1000 /users/{folder_name}/code.c")
            transfer.backup(project, archive, lambda: None, types=("images", "webui", "terminal"), namespace=namespace,
                            compression_level=0, terminal_key=key)
            command(["docker", "volume", "rm", *volumes])
            command(["docker", "image", "rm", tags[-1]])
            target = project / config.TERMINAL_SECRET
            restored = transfer.restore(project, transfer.open_archive(archive), namespace=namespace)
            self.assertEqual(restored.types, ("images", "webui", "terminal"))
            self.assertEqual(target.read_bytes(), secret)
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(volume_shell(f"cat /users/{folder_name}/code.c; stat -c ' %u:%g' /users/{folder_name}/code.c;"
                                          f" stat -c ' %a' /users/{folder_name}").split(),
                             ["persistent", "work", "1000:1000", "700"])
            self.assertEqual(labels(), transfer.terminal_volume_labels(namespace))

            # The terminal type alone brings the WebUI data that owns its accounts.
            terminal_archive = archive.with_name("terminal-only.tar.gz")
            transfer.backup(project, terminal_archive, lambda: None, types=("webui", "terminal"), namespace=namespace,
                            terminal_key=target)
            command(["docker", "volume", "rm", *volumes])
            target.unlink()
            restored = transfer.restore(project, transfer.open_archive(terminal_archive), ("terminal",),
                                        namespace=namespace)
            self.assertEqual(restored.types, ("webui", "terminal"))
            self.assertEqual(target.read_bytes(), secret)
            self.assertEqual(volume_shell(f"cat /users/{folder_name}/code.c"), "persistent work")

    # Offline and connected workspaces survive a cold restart of their terminal server.
    def test_offline_and_connected_workspaces_survive_a_cold_restart(self):
        # Each profile uses its own Compose project, volumes and labels, so both run at once.
        bridge_options = self.bridge_options()
        check_terminal_scripts()

        # Run both profile checks concurrently, each with its own WebUI volume name.
        with ThreadPoolExecutor(max_workers=2) as executor:
            checks = {
                profile: executor.submit(self.check_profile, profile, webui, bridge_options=bridge_options)
                for profile, webui in (("offline", "open-webui"), ("online", "open-webui-online"))
            }
            for profile, check in checks.items():
                with self.subTest(profile=profile):
                    check.result()

    # Select the bridge isolation options that the installed Docker Engine supports.
    def bridge_options(self):
        version = docker_server_version()
        major = int(version.split(".")[0])
        if major < 26:
            self.skipTest(f"The terminal server requires Docker Engine 26 or newer (found {version}).")
        if major >= 28:
            return {"com.docker.network.bridge.gateway_mode_ipv4": "isolated"}
        if os.environ.get("ALLOW_LEGACY_TERMINAL_BRIDGE") == "1":
            return {}
        return {"com.docker.network.bridge.inhibit_ipv4": "true"}

    # Render the packaged Compose configuration with a generated terminal key.
    @staticmethod
    def render_with_key(folder, project, profiles):
        key = folder / "terminal-server.key"
        key.write_text(secrets.token_urlsafe(32), encoding="utf-8")
        key.chmod(0o600)
        packaged = cli.Compose(folder, project_name=project, files=[DATA / "compose.yml"])
        env = dict(os.environ, **packaged.variables())
        env.update(LOAF_TERMINAL_SECRET_FILE=str(key), LOAF_TERMINAL_COMMAND_SECONDS="15",
                   LOAF_TERMINAL_NETWORK="isolated")
        step = cli.Step(profiles, ("config", "--format", "json"))

        return json.loads(compose_command(packaged, step, env=env))

    # Start one profile, seed data, restart it and verify the saved workspace survives.
    def check_profile(self, profile, webui, *, bridge_options):
        project = f"loaf-test-webui-{uuid4().hex}"
        control = f"{project}_terminal-control"
        # The terminal image uses these persisted labels for workspace ownership.
        label = f"label={transfer.WORKSPACE_PROJECT_LABEL}={project}"
        self.addCleanup(self.remove_terminal_assets, project)
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            profiles = (profile, "terminal")
            original = self.render_with_key(folder, project, profiles)

            # Use the packaged services with disposable data and a closed network.
            # This test exercises the WebUI connection without starting inference.
            services = {name: original["services"][name] for name in (webui, "terminal-server")}
            poll_fixture_health(services)
            services["terminal-server"]["image"] = self.image
            if not bridge_options:
                services["terminal-server"]["working_dir"] = "/opt/loaf-terminal"
                services["terminal-server"]["entrypoint"] = [
                    "/usr/bin/python3", "-c",
                    "import asyncio; from provisioner import serve; asyncio.run(serve(allow_legacy_bridge=True))",
                ]
            services[webui].pop("depends_on")
            services[webui].pop("ports")
            services[webui]["environment"].update(
                ENABLE_TOOL_SERVERS="true", ENABLE_INITIAL_ADMIN_SIGNUP="true",
                ENABLE_OLLAMA_API="false", ENABLE_VERSION_UPDATE_CHECK="false",
                RAG_EMBEDDING_ENGINE="ollama", WEBUI_SECRET_KEY=secrets.token_urlsafe(32),
            )
            private_network = {"terminal-control": {}}
            services[webui]["networks"] = dict(private_network)
            networks = {"terminal-control": original["networks"]["terminal-control"]}
            if profile == "online":
                # Represent the online attachment with an internal bridge so
                # even the seed phase requires neither Internet nor host changes.
                services[webui]["networks"]["connected"] = {}
                networks["connected"] = {"internal": True, "name": f"{project}_connected"}
            fixture = {
                "services": services,
                "networks": networks,
                "volumes": {"open-webui": {"name": f"{project}-open-webui"}},
                "secrets": original["secrets"],
            }
            path = folder / "compose.json"
            compose = cli.Compose(folder, project_name=project, files=[path])

            # Run a command for this fixture's profiles.
            def invoke(*arguments):
                return compose_command(compose, cli.Step(profiles, arguments))

            # Run one phase of the shared terminal-server check script.
            def check(phase, *args):
                script = Path(__file__).with_name("terminal_server_checks.py").read_text(encoding="utf-8")
                output = self.run_control_client(project, script, webui, phase, *args, timeout=270)
                retained = json.loads(output) if phase == "seed" else None

                # Wait for the labelled containers to settle before checking their networks.
                expected = [retained] if retained else []
                deadline = monotonic() + 15
                while True:
                    # Draft containers have no chat label; deleted chats lose their container.
                    ids = command([
                        "docker", "ps", "-a", "--filter", label, "--format", '{{.Label "loaf.terminal.chat-id"}}',
                    ]).split()
                    if ids == expected or monotonic() >= deadline:
                        self.assertEqual(ids, expected)
                        break
                    sleep(0.25)
                self.assertTrue(transfer.terminal_volume_exists(folder, project))
                runners = command(["docker", "ps", "-q", "--filter", label]).split()
                self.assertEqual(len(runners), 3 if retained else 2)

                # Every workspace container gets its own isolated bridge.
                deadline = monotonic() + 15
                while True:
                    workspace_networks = command(["docker", "network", "ls", "-q", "--filter", label]).split()
                    if len(workspace_networks) == len(runners) or monotonic() >= deadline:
                        break
                    sleep(0.25)
                self.assertEqual(len(workspace_networks), len(runners))
                for network in json.loads(command(["docker", "network", "inspect", *workspace_networks])):
                    self.assertTrue(network["Internal"])
                    self.assertFalse(network["EnableIPv6"])
                    options = network["Options"] or {}
                    for option, value in bridge_options.items():
                        self.assertEqual(options.get(option), value)
                    if bridge_options:
                        bridge = f"br-{network['Id'][:12]}"
                        interface, = json.loads(command(["ip", "-j", "address", "show", "dev", bridge]))
                        ipv4 = [address for address in interface["addr_info"] if address["family"] == "inet"]
                        self.assertEqual(ipv4, [], bridge)

                # Workspaces may reach the provisioner but not each other.
                if bridge_options:
                    provisioner = invoke("ps", "-q", "terminal-server").strip()
                    self.check_workspace_routes(runners, provisioner, control)
                return retained

            # Start the fixture and return the WebUI container ID.
            def start():
                invoke("up", "-d", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "150", *services)
                return invoke("ps", "-q", webui).strip()

            # Read the network names attached to a container.
            def webui_networks(container):
                return set(json.loads(command([
                    "docker", "inspect", "--format", "{{json .NetworkSettings.Networks}}", container,
                ])))

            # CodeQL py/clear-text-storage-sensitive-data: this is the Compose
            # fixture for the test run, not secret material.
            path.write_text(json.dumps(fixture), encoding="utf-8")

            try:
                # Seed a saved chat and a temporary one, then verify the network attachment.
                webui_container = start()
                retained = check("seed")
                if profile == "online":
                    uplink = networks["connected"]["name"]
                    self.assertEqual(webui_networks(webui_container), {control, uplink})
                    command(["docker", "network", "disconnect", uplink, webui_container])
                    services[webui]["networks"] = private_network
                self.assertEqual(webui_networks(webui_container), {control})

                # A normal stop keeps stopped containers for the next start.
                invoke("down", "--timeout", "45")
                # The drafts and the retained chat keep their stopped containers for the next start.
                self.assertEqual(command(["docker", "ps", "-q", "--filter", label]).strip(), "")
                self.assertEqual(len(command(["docker", "ps", "-aq", "--filter", label]).split()), 3)

                networks.pop("connected", None)

                # Exercise a palette change without replacing the saved chat's workspace.
                palette = "reduced" if profile == "offline" else "standard"
                services["terminal-server"]["environment"]["LOAF_TERMINAL_TOOL_PALETTE"] = palette
                # CodeQL py/clear-text-storage-sensitive-data: refreshed Compose
                # fixture only, not secret material.
                path.write_text(json.dumps(fixture), encoding="utf-8")

                self.assertEqual(webui_networks(start()), {control})
                check("reopen", retained, palette)
            finally:
                invoke("down", "--volumes", "--timeout", "45")

    # Verify workspaces lack default routes and IPv6 and cannot reach each other.
    def check_workspace_routes(self, runners, provisioner, control):
        inspected = json.loads(command(["docker", "inspect", *runners, provisioner]))
        broker = inspected.pop()["NetworkSettings"]["Networks"][control]["IPAddress"]
        addresses = []
        for runner in inspected:
            network, = runner["NetworkSettings"]["Networks"].values()
            addresses.append(network["IPAddress"])

        # Each workspace probes the broker and every peer except itself.
        for index, runner in enumerate(runners):
            peers = addresses[:index] + addresses[index + 1:]
            command(["docker", "exec", "-i", runner, "/usr/bin/python3", "-", broker, *peers], input="""
import socket
import sys
from pathlib import Path

routes = Path("/proc/net/route").read_text().splitlines()[1:]
assert all(route.split()[1] != "00000000" for route in routes), routes
ipv6 = Path("/proc/net/if_inet6")
assert not ipv6.is_file() or not ipv6.read_text().strip(), "IPv6 enabled in workspace"
for target in sys.argv[1:]:
    try:
        with socket.create_connection((target, 8000), timeout=0.75):
            raise AssertionError(f"Workspace reached {target}")
    except OSError:
        pass
""")


# The runner API test needs the pinned Open Terminal package and httpx.
def check_runner_api_dependencies():
    expected = config.OPEN_TERMINAL_IMAGE.split("@")[0].rsplit(":", 1)[1].removesuffix("-slim")
    try:
        installed = version("open-terminal")
    except PackageNotFoundError:
        installed = "no installed distribution"
    if installed != expected:
        raise AssertionError(f"The runner API test requires Open Terminal {expected} (found {installed}). "
                             "Run `loaf setup test-packages` in the test environment.")
    if importlib.util.find_spec("httpx") is None:
        raise AssertionError("The runner API test requires httpx. Run `loaf setup test-packages` in the test environment.")


# Real runner API tests that exercise the pinned Open Terminal package.
@unittest.skipUnless(importlib.util.find_spec("open_terminal"), "Install the pinned Open Terminal for API tests.")
class RunnerTests(unittest.IsolatedAsyncioTestCase):
    preconditions = (Precondition("Open Terminal runner API dependencies", check_runner_api_dependencies),)

    # A command that outlives its limit exits with a non-running status.
    async def test_real_tool_process_exits_when_its_limit_expires(self):
        from httpx import ASGITransport, AsyncClient

        # HOME and the Open Terminal feature flags point the app at the temporary folder.
        with TemporaryDirectory() as folder, patch.dict(os.environ, {
            "HOME": folder,
            "OPEN_TERMINAL_API_KEY": "test-key",
            "OPEN_TERMINAL_LOG_DIR": str(Path(folder) / "logs"),
            "OPEN_TERMINAL_MULTI_USER": "false",
            "OPEN_TERMINAL_ENABLE_BROWSER": "false",
            "OPEN_TERMINAL_ENABLE_DESKTOP": "false",
            "OPEN_TERMINAL_ENABLE_NOTEBOOKS": "false",
        }):
            module = load_component("runner")
            app = module.build_app(0.25)

            async with app.router.lifespan_context(app), AsyncClient(
                transport=ASGITransport(app=app), base_url="http://runner",
            ) as client:
                # Discovery advertises the terminal feature and the execute tool.
                self.assertTrue((await client.get("/api/config")).json()["features"]["terminal"])
                self.assertIn("/execute", (await client.get("/openapi.json")).json()["paths"])

                # A sleep longer than the app's limit must stop as exited.
                headers = {"Authorization": "Bearer test-key"}
                response = await client.post("/execute?wait=8", headers=headers, json={
                    "command": "sleep 30", "cwd": folder,
                })
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                self.assertNotEqual(result["status"], "running")
                self.assertNotEqual(result["exit_code"], 0)
