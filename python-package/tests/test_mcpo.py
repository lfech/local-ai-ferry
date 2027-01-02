"""Verify the MCPO definition, Compose integration and disconnected tools."""

import asyncio
import importlib.util
from contextlib import asynccontextmanager, closing, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from threading import Event
import time
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from loaf import cli, config, mcpo, testing, transfer
from loaf.testgroups import optional
from loaf.testing import TestImage, images
from tests import DATA, ROOT, StockDefaultsTestCase
from tests.docker_support import (
    DEFAULT_IMAGES, DOCKER_COMPOSE, DOCKER_ENGINE_26, command, compose_command, local_image_precondition,
    remove_namespace_images, warm_up_name,
)


# The hardware example definition used across the tests.
def example():
    return json.loads((ROOT / "docs/examples/mcpo/mcpo.hardware.json").read_text(encoding="utf-8"))


# Load the Open WebUI connection module from the image sources.
def webui_connections_module():
    path = DATA / "docker/open-webui/mcpo_connections.py"
    spec = importlib.util.spec_from_file_location("loaf_mcpo_connections_test", path)
    connections = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(connections)
    return connections


# Definition validation and CLI/plan integration for MCPO (MCP-1).
class McpoDefinitionTests(StockDefaultsTestCase):
    def setUp(self):
        stored = patch.object(cli.luntu, "stored_settings", return_value=None)
        stored.start()
        self.addCleanup(stored.stop)

    # Checked-in examples are valid and named as documented.
    def test_example_definitions_validate(self):
        examples = sorted((ROOT / "docs/examples/mcpo").glob("*.json"))
        self.assertEqual([path.name for path in examples],
                         ["mcpo.code.json", "mcpo.hardware.json", "mcpo.python.json"])
        for path in examples:
            with self.subTest(example=path.name):
                self.assertIn("mcpServers", mcpo.parse(path.read_bytes()))

    # Only pinned package specs through npx or uvx are accepted.
    def test_definition_only_accepts_pinned_package_stdio(self):
        self.assertEqual(mcpo.parse(mcpo.json_bytes(example())), example())
        for spec in ("foo", "foo@latest", "foo@^1.0.0", "git+https://example/foo", "./foo@1.0.0"):
            with self.subTest(spec=spec), self.assertRaisesRegex(ValueError, "package@X.Y.Z"):
                mcpo.parse(mcpo.json_bytes({"mcpServers": {"sample": {"command": "npx", "args": ["-y", spec]}}}))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            mcpo.parse(b'{"mcpServers":{},"mcpServers":{}}')
        for args in (["--from", "mcp-server-time==2026.11.11", "mcp-server-time"],
                     ["--from", "mcp-server-time==2026.11.11", "python", "-m", "mcp_server_time"]):
            definition = {"mcpServers": {"sample": {"command": "uvx", "args": args}}}
            self.assertEqual(mcpo.parse(mcpo.json_bytes(definition)), definition)
        for args in (["--from", "mcp-server-time", "mcp-server-time"],
                     ["--from", "mcp-server-time==2025.8.4", "../other"],
                     ["--from", "mcp-server-time==2025.8.4", "python", "-c", "print(1)"]):
            with self.subTest(args=args), self.assertRaises(ValueError):
                mcpo.parse(mcpo.json_bytes({"mcpServers": {"sample": {"command": "uvx", "args": args}}}))

        for name in (None, "", " ", "First line\nSecond line"):
            definition = {"mcpServers": {"sample": {
                "command": "npx", "args": ["-y", "package@1.0.0"], "displayName": name,
            }}}
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "displayName"):
                mcpo.parse(mcpo.json_bytes(definition))

    # Downloads prepare only when selected; serving checks only when started.
    def test_cli_prepares_only_selected_downloads_and_serving_checks_only(self):
        with TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "config").mkdir()
            (project / "config/luntu.ini").write_text("[mcpo]\nenabled = true\n", encoding="utf-8")
            (project / "config/mcpo.json").write_bytes(mcpo.json_bytes(example()))
            for arguments, prepares in (
                (["download", "mcpo"], True),
                (["download", "models"], None),
                (["download"], True),
            ):
                with (self.subTest(arguments=arguments), patch.object(mcpo, "prepare") as prepare,
                      patch.object(cli, "execute_plan") as execute, patch.object(cli, "models_command"), redirect_stdout(StringIO())):
                    self.assertEqual(cli.main(["--project-dir", folder, *arguments]), 0)
                    if prepares is None:
                        prepare.assert_not_called()
                    else:
                        self.assertIs(prepare.call_args.kwargs["online"], prepares)

    # Preparation output is hidden unless verbose.
    def test_download_hides_mcpo_preparation_output_without_verbose(self):
        with TemporaryDirectory() as folder:
            project = Path(folder)
            (project / "config").mkdir()
            (project / "config/luntu.ini").write_text("[mcpo]\nenabled = true\n", encoding="utf-8")
            (project / "config/mcpo.json").write_bytes(mcpo.json_bytes(example()))

            # Simulate noisy npm output and report a generation.
            def prepare(*_args, **_kwargs):
                print("npm download noise")
                return "generation"

            for options, visible in (([], False), (["-v"], True)):
                with (self.subTest(options=options), patch.object(mcpo, "prepare", side_effect=prepare),
                      patch.object(cli, "execute_plan"), redirect_stdout(StringIO()) as output):
                    self.assertEqual(cli.main(["--project-dir", folder, *options, "download", "mcpo"]), 0)
                    text = output.getvalue()
                    self.assertIn("Prepare MCPO tools", text)
                    self.assertEqual("npm download noise" in text, visible)

    # Offline preparation without a generation fails before any Docker write.
    def test_offline_missing_generation_blocks_without_docker_writes(self):
        with patch("loaf.mcpo.subprocess.check_output", side_effect=["1.45", 'sha256:fixture ["sha256:layer"]', ""]), \
                patch("loaf.mcpo.subprocess.run") as run:
            with self.assertRaisesRegex(config.ConfigError, "no prepared tools"):
                mcpo.prepare(ROOT, "loaf", example(), config.NPM_REGISTRY, online=False)
            run.assert_not_called()

    # Failed tool downloads are logged, the remaining tools still install.
    def test_download_prints_only_failing_tool_logs_and_keeps_going(self):
        # Load the runtime module from the image sources.
        path = DATA / "docker/mcpo/runtime.py"
        spec = importlib.util.spec_from_file_location("loaf_mcpo_runtime_test", path)
        runtime = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runtime)
        definition = {"mcpServers": {
            "broken": {"command": "npx", "args": ["-y", "broken@1.0.0"]},
            "clock": {"command": "uvx", "args": ["--from", "clock==1.0.0", "clock"]},
            "working": {"command": "npx", "args": ["-y", "working@2.0.0"]},
        }}

        # Install tools in the order given; only the broken one fails.
        def install(project, alias, server, registry, lock, output):
            output.write(f"Installer log for {alias}\n")
            if alias == "broken":
                raise subprocess.CalledProcessError(1, ["npm", "ci"])
            script = project / "server.js"
            script.touch()
            return script

        with TemporaryDirectory() as folder:
            target = Path(folder)
            with (patch.object(runtime, "prepare_npm", side_effect=install) as npm,
                  patch.object(runtime.shutil, "which", return_value=None), redirect_stderr(StringIO()) as output,
                  self.assertRaisesRegex(ValueError, "Downloads failed for broken, clock")):
                runtime.prepare({"definition": definition, "registry": config.NPM_REGISTRY}, target)
            self.assertEqual(sorted(call.args[1] for call in npm.call_args_list), ["broken", "working"])
            self.assertTrue((target / "tools/working/entrypoint.json").is_file())
            self.assertFalse((target / "ready.json").exists())

        log = output.getvalue()
        for line in ("Downloading broken (broken@1.0.0)", "Downloading clock (clock==1.0.0)",
                     "Downloading working (working@2.0.0)", "Installer log for broken", "Download failed for clock",
                     "lacks Python tool support"):
            self.assertIn(line, log)
        self.assertNotIn("Installer log for working", log)

    # Parallel downloads report failures in definition order even when a later tool fails first.
    def test_parallel_download_failures_are_deterministic_and_independent(self):
        path = DATA / "docker/mcpo/runtime.py"
        spec = importlib.util.spec_from_file_location("loaf_mcpo_runtime_parallel_test", path)
        runtime = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runtime)
        definition = {"mcpServers": {
            "zeta": {"command": "npx", "args": ["-y", "zeta@1.0.0"]},
            "alpha": {"command": "npx", "args": ["-y", "alpha@1.0.0"]},
            "working": {"command": "npx", "args": ["-y", "working@2.0.0"]},
        }}
        alpha_finished = Event()

        # Make the later tool finish failing before the earlier one.
        def install(project, alias, server, registry, lock, output):
            output.write(f"Installer log for {alias}\n")
            if alias == "alpha":
                alpha_finished.set()
                raise subprocess.CalledProcessError(1, ["npm", "ci"])
            if alias == "zeta":
                alpha_finished.wait(5)
                raise subprocess.CalledProcessError(1, ["npm", "ci"])
            script = project / "server.js"
            script.touch()
            return script

        with TemporaryDirectory() as folder:
            target = Path(folder)
            with (patch.object(runtime, "prepare_npm", side_effect=install) as npm,
                  redirect_stderr(StringIO()) as output,
                  self.assertRaisesRegex(ValueError, "Downloads failed for alpha, zeta")):
                runtime.prepare({"definition": definition, "registry": config.NPM_REGISTRY}, target)
            self.assertEqual(sorted(call.args[1] for call in npm.call_args_list), ["alpha", "working", "zeta"])
            self.assertTrue(alpha_finished.is_set())
            self.assertTrue((target / "tools/working/entrypoint.json").is_file())
            self.assertFalse((target / "ready.json").exists())

        log = output.getvalue()
        self.assertLess(log.index("Download failed for zeta"), log.index("Download failed for alpha"))
        self.assertIn("Installer log for zeta", log)
        self.assertIn("Installer log for alpha", log)
        self.assertNotIn("Installer log for working", log)

    # Offline probes run concurrently but report failures in definition order.
    def test_probe_failures_are_deterministic_and_independent(self):
        path = DATA / "docker/mcpo/runtime.py"
        spec = importlib.util.spec_from_file_location("loaf_mcpo_runtime_probe_test", path)
        runtime = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runtime)
        definition = {"mcpServers": {
            "zeta": {"command": "npx", "args": ["-y", "zeta@1.0.0"]},
            "alpha": {"command": "npx", "args": ["-y", "alpha@1.0.0"]},
            "working": {"command": "npx", "args": ["-y", "working@1.0.0"]},
        }}
        alpha_finished = Event()
        probed = []

        class Parameters:
            def __init__(self, **kwargs):
                self.arguments = kwargs

        @asynccontextmanager
        async def stdio_client(parameters, *, errlog):
            alias = Path(parameters.arguments["cwd"]).name
            probed.append(alias)
            errlog.write(f"Probe log for {alias}\n")
            errlog.flush()
            if alias == "alpha":
                alpha_finished.set()
                raise RuntimeError("alpha probe failed")
            if alias == "zeta":
                await asyncio.to_thread(alpha_finished.wait, 5)
                raise RuntimeError("zeta probe failed")
            yield None, None

        class Session:
            def __init__(self, receive, send):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def initialize(self):
                pass

            async def list_tools(self):
                return SimpleNamespace(tools=[SimpleNamespace(name="enabled")])

        mcp = ModuleType("mcp")
        mcp.__path__ = []
        client = ModuleType("mcp.client")
        client.__path__ = []
        stdio = ModuleType("mcp.client.stdio")
        mcp.ClientSession = Session
        mcp.StdioServerParameters = Parameters
        stdio.stdio_client = stdio_client
        client.stdio = stdio
        mcp.client = client

        with TemporaryDirectory() as folder, patch.dict(sys.modules, {
            "mcp": mcp, "mcp.client": client, "mcp.client.stdio": stdio,
        }), redirect_stderr(StringIO()) as output:
            root = Path(folder)
            (root / "definition.json").write_text(json.dumps(definition), encoding="utf-8")
            for alias in definition["mcpServers"]:
                project = root / "tools" / alias
                (project / "node_modules").mkdir(parents=True)
                (project / "node_modules/server.js").touch()
                runtime.write(project / "entrypoint.json", f"tools/{alias}/node_modules/server.js")
            with self.assertRaisesRegex(ValueError, "Offline verification failed for alpha, zeta"):
                asyncio.run(runtime.probe_servers(root))

        log = output.getvalue()
        self.assertEqual(sorted(probed), ["alpha", "working", "zeta"])
        self.assertTrue(alpha_finished.is_set())
        self.assertLess(log.index("Offline verification failed for zeta"),
                        log.index("Offline verification failed for alpha"))
        self.assertIn("Probe log for zeta", log)
        self.assertIn("Probe log for alpha", log)
        self.assertNotIn("Probe log for working", log)

    # A failed preparation or probe leaves no published generation.
    def test_failed_download_or_probe_does_not_publish(self):
        for phase in ("prepare", "probe"):
            with (self.subTest(phase=phase),
                  patch.object(mcpo.subprocess, "check_output", side_effect=["1.45", 'sha256:fixture ["sha256:layer"]', ""]),
                  patch.object(mcpo.subprocess, "run") as run, patch.object(mcpo, "docker_run") as docker):
                docker.side_effect = [subprocess.CalledProcessError(1, ["docker"])] if phase == "prepare" else [
                    None, subprocess.CalledProcessError(1, ["docker"]),
                ]
                with self.assertRaisesRegex(config.ConfigError, "retry 'loaf download mcpo'"):
                    mcpo.prepare(ROOT, "loaf", example(), config.NPM_REGISTRY, online=True)
                self.assertEqual([call.args[2] for call in docker.call_args_list],
                                 ["prepare"] if phase == "prepare" else ["prepare", "probe"])
                run.assert_not_called()

    # A configured display name updates while saved settings survive.
    def test_configured_display_name_updates_without_losing_saved_settings(self):
        connections = webui_connections_module()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "webui.db"
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE config (key TEXT, value JSON)")
                managed = {"info": {"id": "loaf-mcpo-design", "name": "Existing design name"}, "key": "old",
                           "config": {"enable": False, "access_grants": [{"principal_id": "engineers"}]}}
                other = {"info": {"id": "other"}, "url": "http://other"}
                db.execute("INSERT INTO config VALUES (?, ?)",
                           (connections.CONFIG_KEY, json.dumps([managed, other])))
                db.commit()
                desired = [{"info": {"id": "loaf-mcpo-design"}, "key": "new", "config": {"enable": True}}]
                connections.sync_database(desired, path)
                actual = json.loads(db.execute("SELECT value FROM config").fetchone()[0])
                self.assertEqual(actual, [{**managed, "key": "new"}, other])
                desired[0]["info"]["name"] = "Design Review"
                connections.sync_database(desired, path)
                actual = json.loads(db.execute("SELECT value FROM config").fetchone()[0])
                self.assertEqual(actual, [{**managed, "key": "new", "info": desired[0]["info"]}, other])
                connections.sync_database([], path)
                self.assertEqual(json.loads(db.execute("SELECT value FROM config").fetchone()[0]), [other])

    # WebUI start applies API keys, tool IDs and model tool settings.
    def test_webui_start_applies_api_key_and_model_tool_settings(self):
        connections = webui_connections_module()
        desired = [{"info": {"id": "loaf-mcpo-" + alias}, "config": {"enable": True, "access_grants": []}}
                   for alias in ("clock", "review")]
        env = {"LOAF_MCPO_GENERATION": "prepared", "LOAF_MCPO_TOOLS": "all", "ENABLE_API_KEYS": "true"}
        with TemporaryDirectory() as folder, patch.object(connections, "connections", return_value=desired) as load:
            path = Path(folder) / "webui.db"
            started = connections.environment(env, path)
            load.assert_called_once_with("prepared")
            self.assertFalse(path.exists())
            self.assertEqual(started["ENABLE_API_KEYS"], "true")
            self.assertEqual(json.loads(started["DEFAULT_MODEL_METADATA"])["toolIds"], [
                "server:loaf-mcpo-clock", "server:loaf-mcpo-review",
            ])
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value JSON)")
                db.execute("CREATE TABLE model (id TEXT PRIMARY KEY, meta JSON)")
                disabled = {**desired[1], "config": {"enable": False, "access_grants": [{"principal_id": "reviewers"}]}}
                db.executemany("INSERT INTO config VALUES (?, ?)", (
                    (connections.API_KEYS_KEY, "false"),
                    (connections.CONFIG_KEY, json.dumps([disabled])),
                    (connections.MODEL_DEFAULTS_KEY, json.dumps({"toolIds": ["server:other", "server:loaf-mcpo-old"]})),
                ))
                db.executemany("INSERT INTO model VALUES (?, ?)", (
                    ("inherits", '{"toolIds":null}'),
                    ("custom", '{"description":"test","toolIds":["custom-tool","server:openapi:loaf-mcpo-old"]}'),
                ))
                db.commit()

                # Read a stored configuration value back as JSON.
                def value(key):
                    return json.loads(db.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone()[0])

                # Read a stored model metadata row back as JSON.
                def model(identity):
                    return json.loads(db.execute("SELECT meta FROM model WHERE id = ?", (identity,)).fetchone()[0])

                clock = ["server:loaf-mcpo-clock"]
                for mode, api_keys, selected in (("all", "true", clock), ("none", "false", []), ("all", "true", clock)):
                    with self.subTest(mode=mode):
                        options = {**env, "LOAF_MCPO_TOOLS": mode, "ENABLE_API_KEYS": api_keys}
                        self.assertEqual(connections.environment(options, path), options)
                        self.assertIs(value(connections.API_KEYS_KEY), api_keys == "true")
                        self.assertEqual(value(connections.MODEL_DEFAULTS_KEY)["toolIds"], ["server:other", *selected])
                        self.assertEqual(model("inherits"), {"toolIds": None})
                        self.assertEqual(model("custom"), {"description": "test", "toolIds": ["custom-tool", *selected]})
                        self.assertEqual(value(connections.CONFIG_KEY)[0], disabled)
                # Starting with MCPO switched off also cleans up previously selected tools.
                connections.environment({"ENABLE_API_KEYS": "true", "LOAF_MCPO_TOOLS": "all"}, path)
                self.assertEqual(value(connections.CONFIG_KEY), [])
                self.assertEqual(value(connections.MODEL_DEFAULTS_KEY)["toolIds"], ["server:other"])
                self.assertEqual(model("custom")["toolIds"], ["custom-tool"])

    # WebUI start makes loaf-terminal the default machine.
    def test_webui_start_makes_loaf_terminal_the_default_machine(self):
        connections = webui_connections_module()
        env = {"MACHINE_CONNECTIONS": json.dumps([{"id": "loaf-terminal", "enabled": True}])}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "webui.db"
            # Without a database yet, seeding carries the default machine and capability.
            started = connections.environment(env, path)
            metadata = json.loads(started["DEFAULT_MODEL_METADATA"])
            self.assertEqual(metadata["machineId"], "loaf-terminal")
            self.assertIs(metadata["capabilities"]["terminal"], True)
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value JSON)")
                db.execute("CREATE TABLE model (id TEXT PRIMARY KEY, meta JSON)")
                db.execute("INSERT INTO config VALUES (?, ?)",
                           (connections.MODEL_DEFAULTS_KEY, json.dumps({"capabilities": {"web_search": True}})))
                db.commit()

                # Read the stored default model metadata back as JSON.
                def metadata():
                    return json.loads(db.execute("SELECT value FROM config WHERE key = ?",
                                                 (connections.MODEL_DEFAULTS_KEY,)).fetchone()[0])

                # A stored connection is authoritative even while the environment still presets one.
                db.execute("INSERT INTO config VALUES (?, ?)", (connections.TERMINAL_CONNECTIONS_KEY, json.dumps(
                    [{"id": "loaf-terminal", "server_type": "terminal", "enabled": False}])))
                db.commit()
                connections.environment(env, path)
                self.assertNotIn("machineId", metadata())

                # A stored enabled connection enables the default machine without the environment.
                db.execute("UPDATE config SET value = ? WHERE key = ?", (json.dumps(
                    [{"id": "loaf-terminal", "server_type": "terminal", "enabled": True}]),
                    connections.TERMINAL_CONNECTIONS_KEY))
                db.commit()
                connections.environment({}, path)
                self.assertEqual(metadata()["machineId"], "loaf-terminal")
                self.assertEqual(metadata()["capabilities"], {"web_search": True, "terminal": True})

                # Without loaf's connection the default machine is removed again.
                db.execute("DELETE FROM config WHERE key = ?", (connections.TERMINAL_CONNECTIONS_KEY,))
                db.commit()
                connections.environment({}, path)
                self.assertNotIn("machineId", metadata())

    # While telemetry is on, the chat trace filter is installed global and active, kept current, then removed.
    def test_webui_start_installs_the_chat_trace_filter_while_telemetry_runs(self):
        connections = webui_connections_module()
        connections.CHAT_TRACES_SOURCE = DATA / "docker/open-webui/otel_chat_traces.py"
        with TemporaryDirectory() as folder:
            path = Path(folder) / "webui.db"
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value JSON)")
                db.execute("CREATE TABLE model (id TEXT PRIMARY KEY, meta JSON)")
                db.execute('CREATE TABLE "user" (id TEXT PRIMARY KEY, role TEXT, created_at INTEGER)')
                db.executemany('INSERT INTO "user" VALUES (?, ?, ?)', [("u2", "admin", 2), ("u1", "user", 1)])
                db.execute("CREATE TABLE function (id TEXT PRIMARY KEY, version_id TEXT, user_id TEXT, name TEXT, "
                           "type TEXT, content TEXT, meta JSON, valves JSON, is_active BOOLEAN, is_global BOOLEAN, "
                           "updated_at INTEGER, created_at INTEGER)")
                db.commit()

                # Read loaf's filter row, or None.
                def row():
                    return db.execute("SELECT user_id, name, type, content, meta, is_active, is_global FROM function "
                                      "WHERE id = ?", (connections.CHAT_TRACES_ID,)).fetchone()

                connections.environment({"LOAF_CHAT_TRACES": "true"}, path)
                owner, name, kind, content, meta, active, globally = row()
                self.assertEqual((owner, name, kind, active, globally),
                                 ("u2", "OpenTelemetry Chat Traces", "filter", 1, 1))
                self.assertEqual(content, connections.CHAT_TRACES_SOURCE.read_text(encoding="utf-8"))
                self.assertEqual(json.loads(meta)["manifest"]["author"], "Local AI Ferry")

                # An administrator's switch stays; changed code is replaced.
                db.execute("UPDATE function SET is_global = 0, content = 'old' WHERE id = ?",
                           (connections.CHAT_TRACES_ID,))
                db.commit()
                connections.environment({"LOAF_CHAT_TRACES": "true"}, path)
                self.assertEqual(row()[3], connections.CHAT_TRACES_SOURCE.read_text(encoding="utf-8"))
                self.assertEqual(row()[6], 0)

                # Without telemetry the filter goes; other functions stay.
                db.execute("INSERT INTO function (id, name, type, content) VALUES ('own', 'Own', 'filter', '')")
                db.commit()
                connections.environment({}, path)
                self.assertIsNone(row())
                self.assertEqual(db.execute("SELECT id FROM function").fetchall(), [("own",)])

    # WebUI start syncs web search settings and the capability flag.
    def test_webui_start_syncs_web_search_settings_and_capability(self):
        connections = webui_connections_module()
        enabled = {"ENABLE_WEB_SEARCH": "true", "SEARXNG_LANGUAGE": "en-US", "WEB_SEARCH_RESULT_COUNT": "7"}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "webui.db"
            started = connections.environment(enabled, path)
            metadata = json.loads(started["DEFAULT_MODEL_METADATA"])
            self.assertIs(metadata["capabilities"]["web_search"], True)
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value JSON)")
                db.execute("CREATE TABLE model (id TEXT PRIMARY KEY, meta JSON)")
                db.executemany("INSERT INTO config VALUES (?, ?)", (
                    (connections.MODEL_DEFAULTS_KEY, json.dumps({"capabilities": {"web_search": False}})),
                    ("web.search.enable", "false"),
                    ("web.search.searxng_language", json.dumps("all")),
                    ("web.search.result_count", "3"),
                ))
                db.commit()
                connections.environment(enabled, path)

                # Decode stored values whether they are JSON text or raw.
                def value(key):
                    raw = db.execute("SELECT value FROM config WHERE key = ?", (key,)).fetchone()[0]
                    return json.loads(raw) if isinstance(raw, (str, bytes, bytearray)) else raw

                self.assertIs(value("web.search.enable"), True)
                self.assertEqual(value("web.search.searxng_language"), "en-US")
                self.assertEqual(value("web.search.result_count"), 7)
                # Disabling web search updates the stored switch without dropping an existing capability.
                connections.environment({}, path)
                self.assertIs(value("web.search.enable"), False)

    # Startup sync replaces stored settings unless it is disabled.
    def test_webui_sync_replaces_stored_settings_unless_disabled(self):
        connections = webui_connections_module()
        loaf = {"ENABLE_SUBAGENTS": "false", "SUBAGENTS_MAX_CONCURRENT": "3", "SUBAGENTS_MAX_ASYNC": "",
                "ENABLE_CODE_INTERPRETER": "false", "CODE_INTERPRETER_ENGINE": "pyodide",
                "ENABLE_IMAGE_GENERATION": "true", "ENABLE_WEB_SEARCH": "true", "ENABLE_API_KEYS": "false",
                "MACHINE_CONNECTIONS": json.dumps([{
                    "id": "loaf-terminal", "key": "new-key", "url": "http://terminal-server:8000",
                    "server_type": "terminal"}])}
        admin = {"subagents.enable": True, "subagents.max_concurrent": 8, "subagents.max_async": 4,
                 "code_interpreter.enable": True, "image_generation.enable": False, "web.search.enable": False,
                 "auth.enable_api_keys": True,
                 connections.TERMINAL_CONNECTIONS_KEY: [{"id": "loaf-terminal", "key": "old-key"}]}
        for disabled in (False, True):
            with self.subTest(disabled=disabled), TemporaryDirectory() as folder:
                path = Path(folder) / "webui.db"
                with closing(sqlite3.connect(path)) as db:
                    db.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value JSON)")
                    db.executemany("INSERT INTO config VALUES (?, ?)",
                                   ((key, json.dumps(value)) for key, value in admin.items()))
                    db.commit()
                    connections.environment(
                        {**loaf, "LOAF_WEBUI_DISABLE_STARTUP_CONFIG_SYNC": str(disabled).lower()}, path)
                    stored = {key: json.loads(value) if isinstance(value, str) else value
                              for key, value in db.execute("SELECT key, value FROM config")}
                expected = admin if disabled else {
                    **admin, "subagents.enable": False, "subagents.max_concurrent": 3, "subagents.max_async": None,
                    "code_interpreter.enable": False, "image_generation.enable": True, "web.search.enable": True,
                    "auth.enable_api_keys": False,
                }
                for key, value in expected.items():
                    if key != connections.TERMINAL_CONNECTIONS_KEY:
                        self.assertEqual(stored[key], value, key)
                # The connection key always follows the current secret.
                self.assertEqual(stored[connections.TERMINAL_CONNECTIONS_KEY][0]["key"], "new-key")
                # A missing row is left to Open WebUI's own seeding from the environment.
                self.assertNotIn("code_interpreter.engine", stored)

    # Restore cleanup removes only loaf's entries for left-out services.
    def test_restore_cleanup_removes_only_what_loaf_saved_for_left_out_services(self):
        """Restore runs the module as a script in the WebUI image; other settings, such as web search, stay."""
        script = (DATA / "docker/open-webui/mcpo_connections.py").read_text(encoding="utf-8")
        admin = {
            "tool_server.connections": [{"info": {"id": "loaf-mcpo-time"}, "config": {"enable": True}},
                                        {"info": {"id": "own"}}],
            "machines.connections": [{"id": "loaf-terminal"}],
            "models.default_metadata": {"machineId": "loaf-terminal", "toolIds": ["server:loaf-mcpo-time", "own"],
                                        "capabilities": {"web_search": True}},
            "web.search.enable": True, "web.search.result_count": 10, "web.search.searxng_language": "de",
            "ui.banners": [{"id": "loaf-web-search-notice"}], "subagents.enable": False,
        }
        for kinds, removed in ((("mcpo",), {"tool_server.connections", "models.default_metadata"}),
                               (("terminal",), {"machines.connections", "models.default_metadata"}),
                               (("terminal", "mcpo"), {"tool_server.connections", "machines.connections",
                                                       "models.default_metadata"})):
            with self.subTest(kinds=kinds), TemporaryDirectory() as folder:
                path = Path(folder) / "webui.db"
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value JSON)")
                    db.execute("CREATE TABLE model (id TEXT PRIMARY KEY, meta JSON)")
                    db.executemany("INSERT INTO config VALUES (?, ?)",
                                   ((key, json.dumps(value)) for key, value in admin.items()))
                    db.execute("INSERT INTO model VALUES ('m', ?)",
                               (json.dumps({"toolIds": ["server:loaf-mcpo-time", "own"]}),))
                subprocess.run([sys.executable, "-c", script.replace("/app/backend/data/webui.db", str(path)), *kinds],
                               check=True, capture_output=True)
                with closing(sqlite3.connect(path)) as db:
                    stored = {key: json.loads(value) if isinstance(value, str) else value
                              for key, value in db.execute("SELECT key, value FROM config")}
                    model, = (json.loads(meta) for meta, in db.execute("SELECT meta FROM model"))
                for key, value in admin.items():
                    if key not in removed:
                        self.assertEqual(stored[key], value, key)
                defaults = stored["models.default_metadata"]
                self.assertEqual(defaults["capabilities"], {"web_search": True})
                if "mcpo" in kinds:
                    self.assertEqual(stored["tool_server.connections"], [{"info": {"id": "own"}}])
                    self.assertEqual(defaults["toolIds"], ["own"])
                    self.assertEqual(model["toolIds"], ["own"])
                else:
                    self.assertEqual(model["toolIds"], ["server:loaf-mcpo-time", "own"])
                if "terminal" in kinds:
                    # An emptied list loses its row, so a later start seeds loaf's connection again.
                    self.assertNotIn("machines.connections", stored)
                    self.assertNotIn("machineId", defaults)
                else:
                    self.assertEqual(defaults["machineId"], "loaf-terminal")

    # WebUI start updates the saved terminal key from the preset.
    def test_webui_start_updates_the_saved_terminal_key(self):
        connections = webui_connections_module()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "webui.db"
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value JSON)")
                db.execute("CREATE TABLE model (id TEXT PRIMARY KEY, meta JSON)")
                db.execute("INSERT INTO config VALUES (?, ?)", (connections.TERMINAL_CONNECTIONS_KEY, json.dumps([
                    {"id": "loaf-terminal", "key": "old-key", "enabled": True, "name": "My Terminal",
                     "url": "http://terminal-server:8000", "server_type": "terminal"},
                    {"id": "other", "key": "other-key"},
                ])))
                db.commit()
                preset = {"MACHINE_CONNECTIONS": json.dumps([{
                    "id": "loaf-terminal", "key": "new-key", "enabled": True,
                    "url": "http://terminal-server:8000", "server_type": "terminal",
                }])}
                connections.environment(preset, path)

                # Index the stored connections by their ID.
                def stored():
                    row = db.execute("SELECT value FROM config WHERE key = ?",
                                     (connections.TERMINAL_CONNECTIONS_KEY,)).fetchone()[0]
                    return {entry["id"]: entry for entry in json.loads(row)}

                self.assertEqual(stored()["loaf-terminal"]["key"], "new-key")
                self.assertEqual(stored()["loaf-terminal"]["name"], "My Terminal")
                self.assertTrue(stored()["loaf-terminal"]["enabled"])
                self.assertEqual(stored()["other"]["key"], "other-key")
                # Without a preset key the saved connection keeps working with its stored key.
                connections.environment({}, path)
                self.assertEqual(stored()["loaf-terminal"]["key"], "new-key")

    # Only the former preset terminal name is renamed on start.
    def test_webui_start_renames_only_the_former_preset_terminal_name(self):
        connections = webui_connections_module()
        preset = {"MACHINE_CONNECTIONS": json.dumps([{"id": "loaf-terminal", "name": "Open Terminal",
                                                               "key": "key", "server_type": "terminal"}])}
        for saved, expected in (("Terminal", "Open Terminal"), ("Build host", "Build host")):
            with self.subTest(saved=saved), TemporaryDirectory() as folder:
                path = Path(folder) / "webui.db"
                with closing(sqlite3.connect(path)) as db:
                    db.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value JSON)")
                    db.execute("CREATE TABLE model (id TEXT PRIMARY KEY, meta JSON)")
                    db.execute("INSERT INTO config VALUES (?, ?)", (connections.TERMINAL_CONNECTIONS_KEY, json.dumps([
                        {"id": "loaf-terminal", "key": "key", "name": saved, "server_type": "terminal"},
                        {"id": "other", "key": "other-key", "name": "Terminal"}])))
                    db.commit()
                    connections.environment(preset, path)
                    row = db.execute("SELECT value FROM config WHERE key = ?",
                                     (connections.TERMINAL_CONNECTIONS_KEY,)).fetchone()[0]
                    names = {entry["id"]: entry["name"] for entry in json.loads(row)}
                    self.assertEqual(names, {"loaf-terminal": expected, "other": "Terminal"})

    # WebUI start replaces the confirmation with a banner.
    def test_webui_start_replaces_the_confirmation_with_a_banner(self):
        connections = webui_connections_module()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "webui.db"
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE config (key TEXT PRIMARY KEY, value JSON)")
                db.execute("CREATE TABLE model (id TEXT PRIMARY KEY, meta JSON)")
                db.execute("INSERT INTO config VALUES (?, ?)", (connections.BANNERS_KEY, json.dumps([
                    {"id": "admin", "type": "info", "content": "keep"}])))
                db.commit()

                # Index the stored banners by their ID.
                def banners():
                    row = db.execute("SELECT value FROM config WHERE key = ?",
                                     (connections.BANNERS_KEY,)).fetchone()[0]
                    return {banner["id"]: banner for banner in json.loads(row)}

                connections.environment({"ENABLE_WEB_SEARCH": "true",
                                         "ENABLE_WEB_SEARCH_CONFIRMATION": "false"}, path)
                self.assertIn(connections.BANNER_ID, banners())
                self.assertIn("admin", banners())
                connections.environment({"ENABLE_WEB_SEARCH": "true",
                                         "ENABLE_WEB_SEARCH_CONFIRMATION": "true"}, path)
                self.assertNotIn(connections.BANNER_ID, banners())
                self.assertIn("admin", banners())

    # MCPO backup type is opt-in and can be selected explicitly.
    def test_backup_type_is_opt_in_and_explicit_selection_is_supported(self):
        self.assertNotIn("tools", transfer.expand_types(["volumes"]))
        self.assertIn("tools", transfer.expand_types(["volumes"], mcpo_available=True))
        self.assertEqual(transfer.expand_types(["tools"]), ("tools",))

    # A custom definition is archived while unrelated JSON is ignored.
    def test_custom_config_definition_is_included_and_other_json_is_ignored(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            definition = root / "alternate.json"
            archive = root / "config.tar"
            definition.write_bytes(mcpo.json_bytes(example()))
            (root / "unused.json").write_text("{}", encoding="utf-8")
            transfer.archive_config(root, archive, mcpo_definition=definition)
            with tarfile.open(archive) as saved:
                self.assertEqual(saved.getnames(), ["config/alternate.json"])
            transfer.stage_files(archive, root / "restore", "config")
            self.assertEqual(mcpo.read(root / "restore/config/alternate.json"), example())

    # Verification refuses a volume that lacks prepared tools.
    def test_verification_refuses_a_volume_without_prepared_tools(self):
        output = BytesIO()
        with tarfile.open(fileobj=output, mode="w") as archive:
            root = tarfile.TarInfo("mcpo")
            root.type = tarfile.DIRTYPE
            archive.addfile(root)
        output.seek(0)
        with self.assertRaisesRegex(transfer.TransferError, "prepared generation"):
            transfer.check_member("tools.tar", output)

    # An excluded archive disables MCPO but keeps its definition.
    def test_excluded_archive_disables_mcpo_and_keeps_its_definition(self):
        with TemporaryDirectory() as folder:
            project = Path(folder)
            config_dir = project / "config"
            config_dir.mkdir()
            (config_dir / "luntu.ini").write_text("[mcpo]\nenabled = true\n", encoding="utf-8")
            definition = config_dir / "mcpo.json"
            definition.write_bytes(mcpo.json_bytes(example()))
            archive_file = project / "without-mcpo.tar.gz"
            transfer.backup(project, archive_file, lambda: None, types=("config",), skip_mcpo=True)
            archive = transfer.open_archive(archive_file)
            self.assertTrue(archive.skip_mcpo)
            self.assertNotIn("tools", archive.items)
            target = project / "target"
            restored = transfer.restore(target, archive, configuration=((), target / "config", ""))
            self.assertFalse(restored.settings.mcpo_enabled)
            self.assertEqual(mcpo.read(target / "config/mcpo.json"), example())


# The MCPO image of the workflow, built once before the suites in a namespace of its own and removed again: the test's own
# Compose build then takes seconds from Docker's build cache.
def warm_up_mcpo(reference):
    name = warm_up_name()
    with TemporaryDirectory(prefix="loaf-mcpo-images-") as folder:
        compose = cli.Compose(Path(folder), namespace=config.namespace(name),
                              settings=config.Settings(mcpo_enabled=True, port=0))
        try:
            compose_command(compose, cli.Step(("mcpo",), ("build", "mcpo")), timeout=1800)
        finally:
            remove_namespace_images(name)


MCPO_IMAGE = TestImage("MCPO workflow", warm_up_mcpo)


# Network and Docker workflow: loaf test network test_mcpo.
@optional("network")
class McpoWorkflowTests(unittest.TestCase):
    preconditions = (DOCKER_COMPOSE, DOCKER_ENGINE_26, local_image_precondition(DEFAULT_IMAGES[2]))

    # Prepare, serve, back up and restore the tools without a registry.
    @images(MCPO_IMAGE)
    def test_prepare_serve_and_restore_without_a_registry(self):
        with TemporaryDirectory(prefix="loaf-mcpo-test-") as folder:
            project = Path(folder)
            namespace = f"loaf-mcpo-test-{uuid4().hex[:12]}"
            image = mcpo.image_name(namespace)
            volume = mcpo.volume_name(namespace)
            helper, backend, webui_image = transfer.image_names(namespace)
            settings = config.Settings(mcpo_enabled=True, port=0)
            compose = cli.Compose(project, namespace=namespace, settings=settings)

            # Remove the named Docker objects, ignoring failures.
            def remove(*args):
                subprocess.run(["docker", *args], capture_output=True, check=False)

            webui_volume = f"{namespace}-chats"
            self.addCleanup(remove, "image", "rm", image, helper, backend, webui_image)
            self.addCleanup(remove, "volume", "rm", volume, webui_volume, f"{namespace}-models")
            self.addCleanup(remove, "network", "rm", *(f"{namespace}_{key}" for key in (
                "mcpo-control", "inference", "web", "terminal-control", "search-control",
            )))
            self.addCleanup(remove, "rm", "-f", f"{namespace}-mcpo-1", f"{namespace}-open-webui-1")
            # The Test images group built the image before; a build that takes long is noted (VER-4).
            started = time.monotonic()
            compose_command(compose, cli.Step(("mcpo",), ("build", "mcpo")), timeout=240)
            testing.note_build(self, time.monotonic() - started)
            command(["docker", "build", "-t", helper, "-"], input=f"FROM {image}\nUSER 0\n")
            command(["docker", "tag", helper, backend])
            # The WebUI image of the namespace is the built one of the default deployment, as after loaf build.
            command(["docker", "tag", DEFAULT_IMAGES[2], webui_image])
            # Select the example plus an extra uvx module definition.
            config_dir = project / "config"
            config_dir.mkdir()
            definition = example()
            definition["mcpServers"]["clock-module"] = {
                "command": "uvx", "args": ["--from", "mcp-server-time==2026.11.11", "python", "-m", "mcp_server_time"],
            }
            selected = config_dir / "alternate.json"
            selected.write_bytes(mcpo.json_bytes(definition))
            (config_dir / "luntu.ini").write_text(
                "[open_terminal]\nenabled = false\n[mcpo]\nenabled = true\nconfig_file = alternate.json\n"
            )

            start = cli.Step(("mcpo",), ("up", "-d", "--wait", "--wait-timeout", "45", "--no-build", "mcpo"))
            start_webui = cli.Step(("offline",), ("up", "-d", "--wait", "--wait-timeout", "100",
                                                       "--no-build", "--no-deps", "open-webui"))
            stop = cli.Step(("mcpo", "offline"), ("down", "--timeout", "1"))

            # Start the stack and exercise every tool through the dispatcher.
            def start_and_verify(restored=False):
                compose_command(compose, start, timeout=65)
                command(["docker", "exec", f"{namespace}-mcpo-1", "python3", "-c", """
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json, os, sys
assert os.getuid() == 10000
assert not Path('/var/run/docker.sock').exists()
base = 'http://127.0.0.1:8000/design-traceability'
try:
    urlopen(base + '/openapi.json', timeout=3)
except HTTPError as exc:
    assert exc.code in (401, 403), exc.code
else:
    raise AssertionError('MCPO schema did not require a key')
key = Path('/srv/mcpo/key').read_text().strip()
headers = {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'}
with urlopen(Request(base + '/openapi.json', headers=headers), timeout=3) as response:
    assert '/create_entities' in json.load(response)['paths']
for alias in ('clock', 'clock-module'):
    url = f'http://127.0.0.1:8000/{alias}/get_current_time'
    with urlopen(Request(url, headers=headers, data=b'{"timezone":"UTC"}'), timeout=3) as response:
        assert 'UTC' in response.read().decode()
url = 'http://127.0.0.1:8000/clock/convert_time'
conversion = b'{"source_timezone":"UTC","time":"08:00","target_timezone":"Asia/Kolkata"}'
with urlopen(Request(url, headers=headers, data=conversion), timeout=3) as response:
    assert '13:30' in response.read().decode()
tasks = 'http://127.0.0.1:8000/review-tasks'
with urlopen(Request(tasks + '/openapi.json', headers=headers), timeout=3) as response:
    paths = json.load(response)['paths']
    assert '/list_todos' in paths and '/delete_todo' not in paths
if sys.argv[1] == 'fresh':
    task = b'{"description":"Review timing report","priority":"high","category":"testing"}'
    with urlopen(Request(tasks + '/add_todo', headers=headers, data=task), timeout=3) as response:
        assert 'Review timing report' in response.read().decode()
with urlopen(Request(tasks + '/list_todos', headers=headers, data=b'{}'), timeout=3) as response:
    assert 'Review timing report' in response.read().decode()
plan = b'{"thought":"Compare timing reports from two builds.","thoughtNumber":1,"totalThoughts":1,"nextThoughtNeeded":false}'
with urlopen(Request('http://127.0.0.1:8000/troubleshooting-plan/sequentialthinking', headers=headers, data=plan),
             timeout=3) as response:
    assert 'thoughtNumber' in response.read().decode()
bench = 'http://127.0.0.1:8000/bench-results'
with urlopen(Request(bench + '/openapi.json', headers=headers), timeout=3) as response:
    paths = json.load(response)['paths']
    assert '/execute_read_query' in paths
    assert {'/drop_table', '/execute_write_query', '/execute_schema_query', '/import_schema'}.isdisjoint(paths)
if sys.argv[1] == 'fresh':
    with urlopen(Request(bench + '/create_database', headers=headers, data=b'{"path":"timing.db"}'),
                 timeout=3) as response:
        assert 'timing.db' in response.read().decode()
    table = {"database_name": "timing.db", "name": "runs", "columns": [{"name": "elapsed_ms", "type": "INTEGER"}]}
    with urlopen(Request(bench + '/create_table', headers=headers, data=json.dumps(table).encode()),
                 timeout=3) as response:
        assert 'runs' in response.read().decode()
    measurement = b'{"database_name":"timing.db","table":"runs","data":[{"elapsed_ms":42}]}'
    with urlopen(Request(bench + '/bulk_insert', headers=headers, data=measurement), timeout=3) as response:
        assert response.status == 200
with urlopen(Request(bench + '/list_databases', headers=headers, data=b'{}'), timeout=3) as response:
    assert 'timing.db' in response.read().decode()
query = b'{"database_name":"timing.db","query":"SELECT elapsed_ms FROM runs"}'
with urlopen(Request(bench + '/execute_read_query', headers=headers, data=query), timeout=3) as response:
    rows = response.read().decode()
    assert 'elapsed_ms' in rows and '42' in rows, rows
with urlopen(Request(base + '/read_graph', headers=headers, data=b'{}'), timeout=3) as response:
    assert ('board-rev-a' in response.read().decode()) == (sys.argv[1] == 'restored')
with urlopen(Request(base + '/create_entities', headers=headers, data=json.dumps({
    'entities': [{'name': 'board-rev-a', 'entityType': 'board', 'observations': ['local source']}]
}).encode()), timeout=3) as response:
    assert response.status == 200
with urlopen(Request(base + '/read_graph', headers=headers, data=b'{}'), timeout=3) as response:
    assert 'board-rev-a' in response.read().decode()
""", "restored" if restored else "fresh"])
                if not restored:
                    compose_command(compose, start_webui, timeout=120)
                    command(["docker", "exec", f"{namespace}-open-webui-1", "python3", "-c", """
import json, sqlite3
from urllib.request import Request, urlopen
with sqlite3.connect('file:/app/backend/data/webui.db?mode=ro', uri=True) as db:
    row = db.execute("SELECT value FROM config WHERE key = 'tool_server.connections'").fetchone()
    tools = {tool['info']['id']: tool for tool in json.loads(row[0])}
assert tools['loaf-mcpo-review-tasks']['info']['name'] == 'Review Tasks'
assert tools['loaf-mcpo-clock']['info']['name'] == 'Time Zones'
assert tools['loaf-mcpo-clock-module']['info']['name'] == 'clock module'
assert tools['loaf-mcpo-troubleshooting-plan']['info']['name'] == 'Troubleshooting Plan'
assert tools['loaf-mcpo-bench-results']['info']['name'] == 'Bench Results (SQLite)'
tool = tools['loaf-mcpo-design-traceability']
assert tool['config']['access_grants'] == []
with urlopen(Request(tool['url'] + '/' + tool['path'], headers={'Authorization': 'Bearer ' + tool['key']}),
             timeout=5) as response:
    assert '/create_entities' in json.load(response)['paths']
"""])
                compose_command(compose, stop)

            # Offline preparation needs the generation created by the download.
            with self.assertRaisesRegex(config.ConfigError, "no prepared tools"):
                mcpo.prepare(project, namespace, definition, config.NPM_REGISTRY, online=False)
            command([sys.executable, "-m", "loaf", "--project-dir", folder, "--namespace",
                     config.namespace_name(namespace), "download", "mcpo"])
            unreachable_registry = "http://127.0.0.1:1/"
            compose.mcpo_generation = mcpo.prepare(project, namespace, definition, unreachable_registry, online=False)
            changed = json.loads(mcpo.json_bytes(definition))
            changed["mcpServers"]["troubleshooting-plan"]["disabledTools"] = ["other"]
            with self.assertRaisesRegex(config.ConfigError, "no prepared tools"):
                mcpo.prepare(project, namespace, changed, unreachable_registry, online=False)
            start_and_verify()
            archive_file = project / "test.tar.gz"
            namespace_name = config.namespace_name(namespace)
            transfer.backup(project, archive_file, lambda: None, types=("images", "tools"), namespace=namespace,
                            compression_level=0,
                            images=transfer.image_groups(config.load(config_dir), namespace)["mcpo"],
                            namespace_name=namespace_name, mcpo_definition=selected)
            archive = transfer.open_archive(archive_file)
            transfer.verify_backup(archive, namespace)
            command(["docker", "volume", "rm", volume])
            transfer.restore(project, archive, namespace=namespace)
            self.assertEqual(mcpo.read(config_dir / "mcpo.json"), definition)
            self.assertTrue(config.load(config_dir).mcpo_enabled)
            self.assertEqual(mcpo.prepare(project, namespace, definition, unreachable_registry, online=False),
                             compose.mcpo_generation)
            start_and_verify(restored=True)


# The MCPO version setting: the shipped lock, a re-lock in the settings folder and the refusals (GEN-6).
