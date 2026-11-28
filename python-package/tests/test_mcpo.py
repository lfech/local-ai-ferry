"""Verify the MCPO definition, Compose integration and disconnected npm tools."""

import importlib.util
from contextlib import closing
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from loaf import cli, config, mcpo, transfer
from tests import DATA, ROOT
from tests.docker_support import command, compose_command


def example():
    return json.loads((ROOT / "docs/examples/mcpo.json").read_text(encoding="utf-8"))


class McpoDefinitionTests(unittest.TestCase):
    def test_definition_only_accepts_pinned_npm_stdio(self):
        self.assertEqual(mcpo.parse(mcpo.json_bytes(example())), example())
        for spec in ("foo", "foo@latest", "foo@^1.0.0", "git+https://example/foo", "./foo@1.0.0"):
            with self.subTest(spec=spec), self.assertRaisesRegex(ValueError, "package@X.Y.Z"):
                mcpo.parse(mcpo.json_bytes({"mcpServers": {"sample": {"command": "npx", "args": ["-y", spec]}}}))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            mcpo.parse(b'{"mcpServers":{},"mcpServers":{}}')

    def test_plans_start_mcpo_before_webui_and_stop_disabled_service(self):
        for profile in cli.SERVING:
            with self.subTest(profile=profile):
                steps = cli.plan(profile, mcpo_server=True)
                self.assertEqual(steps[2].arguments[-1], "mcpo")
                self.assertEqual(steps[3].arguments[-1], cli.SERVICES[profile][-1])
                self.assertIn("mcpo", cli.plan(profile, mcpo_server=False)[1].arguments)
        self.assertNotIn("mcpo", cli.plan("build", mcpo_server=False)[-1].arguments)
        self.assertIn("mcpo", cli.plan("build", mcpo_server=True)[-1].arguments)
        self.assertIn("mcpo", cli.plan("stop", mcpo_server=False)[-1].profiles)

    def test_offline_missing_generation_blocks_without_docker_writes(self):
        with patch("loaf.mcpo.subprocess.check_output", side_effect=["1.45", "sha256:fixture", ""]), \
                patch("loaf.mcpo.subprocess.run") as run:
            with self.assertRaisesRegex(config.ConfigError, "no prepared tools"):
                mcpo.prepare(ROOT, "loaf", example(), config.NPM_REGISTRY, online=False)
            run.assert_not_called()

    def test_preserves_unmanaged_connections_and_saved_access_grants(self):
        module = DATA / "docker/open-webui/mcpo_connections.py"
        spec = importlib.util.spec_from_file_location("loaf_mcpo_connections_test", module)
        connections = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(connections)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "webui.db"
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE config (key TEXT, value JSON)")
                managed = {"info": {"id": "loaf-mcpo-design"}, "key": "old", "config": {"enable": False}}
                other = {"info": {"id": "other"}, "url": "http://other"}
                db.execute("INSERT INTO config VALUES (?, ?)",
                           (connections.CONFIG_KEY, json.dumps([managed, other])))
                db.commit()
                desired = [{**managed, "key": "new", "config": {"enable": True}}]
                self.assertTrue(connections.sync_database(desired, path))
                actual = json.loads(db.execute("SELECT value FROM config").fetchone()[0])
                self.assertEqual(actual, [{**managed, "key": "new"}, other])
                connections.sync_database([], path)
                self.assertEqual(json.loads(db.execute("SELECT value FROM config").fetchone()[0]), [other])

    def test_backup_type_is_opt_in_and_explicit_selection_is_supported(self):
        self.assertNotIn("mcpo", transfer.expand_types(["volumes"]))
        self.assertIn("mcpo", transfer.expand_types(["volumes"], mcpo_available=True))
        self.assertEqual(transfer.expand_types(["mcpo"]), ("mcpo",))

    def test_custom_config_definition_is_included_and_other_json_is_ignored(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            definition = root / "alternate.json"
            archive = root / "config.tar"
            definition.write_bytes(mcpo.json_bytes(example()))
            (root / "unused.json").write_text("{}", encoding="utf-8")
            transfer.archive_config(root, archive, exclude_file=None, mcpo_definition=definition)
            with tarfile.open(archive) as saved:
                self.assertEqual(saved.getnames(), ["config/alternate.json"])
            transfer.stage_files(archive, root / "restore", "config")
            self.assertEqual(mcpo.read(root / "restore/config/alternate.json"), example())

    def test_verification_refuses_a_volume_without_prepared_tools(self):
        output = BytesIO()
        with tarfile.open(fileobj=output, mode="w") as archive:
            root = tarfile.TarInfo("mcpo")
            root.type = tarfile.DIRTYPE
            archive.addfile(root)
        output.seek(0)
        with self.assertRaisesRegex(transfer.TransferError, "prepared generation"):
            transfer.check_member("mcpo.tar", output)

    def test_excluded_archive_disables_mcpo_and_keeps_its_definition(self):
        with TemporaryDirectory() as folder:
            project = Path(folder)
            config_dir = project / "config"
            config_dir.mkdir()
            (config_dir / "config.ini").write_text("[mcpo]\nenabled = true\n", encoding="utf-8")
            definition = config_dir / "mcpo.json"
            definition.write_bytes(mcpo.json_bytes(example()))
            archive_file = project / "without-mcpo.tar.gz"
            transfer.backup(project, archive_file, lambda: None, types=("config",), skip_mcpo=True)
            archive = transfer.open_archive(archive_file)
            self.assertTrue(archive.skip_mcpo)
            self.assertNotIn("mcpo", archive.items)
            target = project / "target"
            restored = transfer.restore(target, archive, configuration=((), target / "config", ""))
            self.assertFalse(restored.settings.mcpo_enabled)
            self.assertEqual(mcpo.read(target / "config/mcpo.json"), example())


@unittest.skipUnless(os.getenv("RUN_MCPO_TESTS") == "1", "Set RUN_MCPO_TESTS=1 for network and Docker MCPO checks.")
class McpoWorkflowTests(unittest.TestCase):
    def test_prepare_serve_and_restore_without_a_registry(self):
        with TemporaryDirectory(prefix="loaf-mcpo-test-") as folder:
            project = Path(folder)
            namespace = f"loaf-mcpo-test-{uuid4().hex[:12]}"
            image = mcpo.image_name(namespace)
            volume = mcpo.volume_name(namespace)
            helper, backend, webui_image = transfer.image_names(namespace)
            settings = config.Settings(mcpo_enabled=True, port=0)
            compose = cli.Compose(project, namespace=namespace, settings=settings)

            def remove(*args):
                subprocess.run(["docker", *args], capture_output=True, check=False)

            webui_volume = f"{namespace}-open-webui"
            self.addCleanup(remove, "image", "rm", image, helper, backend, webui_image)
            self.addCleanup(remove, "volume", "rm", volume, webui_volume)
            self.addCleanup(remove, "network", "rm", *(f"{namespace}_{key}" for key in (
                "mcpo-control", "inference", "web", "terminal-control",
            )))
            self.addCleanup(remove, "rm", "-f", f"{namespace}-mcpo-1", f"{namespace}-open-webui-1")
            compose_command(compose, cli.Step(("mcpo",), ("build", "mcpo")), timeout=240)
            command(["docker", "build", "-t", helper, "-"], input=f"FROM {image}\nUSER 0\n")
            command(["docker", "tag", helper, backend])
            compose_command(compose, cli.Step(("offline",), ("build", "open-webui")), timeout=240)
            config_dir = project / "config"
            config_dir.mkdir()
            definition = example()
            definition["mcpServers"]["planning"] = {
                "command": "npx", "args": ["-y", "@modelcontextprotocol/server-sequential-thinking@2.2.0"],
            }
            selected = config_dir / "alternate.json"
            selected.write_bytes(mcpo.json_bytes(definition))

            start = cli.Step(("mcpo",), ("up", "-d", "--wait", "--wait-timeout", "45", "--no-build", "mcpo"))
            start_webui = cli.Step(("offline",), ("up", "-d", "--wait", "--wait-timeout", "100",
                                                       "--no-build", "--no-deps", "open-webui"))
            stop = cli.Step(("mcpo", "offline"), ("down",))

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
with urlopen(Request(base + '/read_graph', headers=headers, data=b'{}'), timeout=3) as response:
    assert ('board-rev-a' in response.read().decode()) == (sys.argv[1] == 'restored')
with urlopen(Request(base + '/create_entities', headers=headers, data=json.dumps({
    'entities': [{'name': 'board-rev-a', 'entityType': 'board', 'observations': ['local source']}]
}).encode()), timeout=3) as response:
    assert response.status == 200
with urlopen(Request(base + '/read_graph', headers=headers, data=b'{}'), timeout=3) as response:
    assert 'board-rev-a' in response.read().decode()
""", "restored" if restored else "fresh"])
                compose_command(compose, start_webui, timeout=120)
                command(["docker", "exec", f"{namespace}-open-webui-1", "python3", "-c", """
import json, sqlite3
from urllib.request import Request, urlopen
with sqlite3.connect('file:/app/backend/data/webui.db?mode=ro', uri=True) as db:
    row = db.execute("SELECT value FROM config WHERE key = 'tool_server.connections'").fetchone()
    tool, = [tool for tool in json.loads(row[0]) if tool['info']['id'] == 'loaf-mcpo-design-traceability']
assert tool['config']['access_grants'] == []
with urlopen(Request(tool['url'] + '/' + tool['path'], headers={'Authorization': 'Bearer ' + tool['key']}),
             timeout=5) as response:
    assert '/create_entities' in json.load(response)['paths']
"""])
                compose_command(compose, stop)

            with self.assertRaisesRegex(config.ConfigError, "no prepared tools"):
                mcpo.prepare(project, namespace, definition, config.NPM_REGISTRY, online=False)
            compose.mcpo_generation = mcpo.prepare(project, namespace, definition, config.NPM_REGISTRY, online=True)
            unreachable_registry = "http://127.0.0.1:1/"
            self.assertEqual(mcpo.prepare(project, namespace, definition, unreachable_registry, online=False),
                             compose.mcpo_generation)
            changed = json.loads(mcpo.json_bytes(definition))
            changed["mcpServers"]["planning"]["disabledTools"] = ["other"]
            with self.assertRaisesRegex(config.ConfigError, "no prepared tools"):
                mcpo.prepare(project, namespace, changed, unreachable_registry, online=False)
            start_and_verify()
            archive_file = project / "test.tar.gz"
            namespace_name = config.namespace_name(namespace)
            transfer.backup(project, archive_file, lambda: None, types=("images", "mcpo"), namespace=namespace,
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
