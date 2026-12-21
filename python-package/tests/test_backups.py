# tests/test_backups.py - Luntu's Backups page (CTL-14): the listing, the tree of parts, the typed commands, the guard's HTTP
# contract and the pause. No Docker daemon is needed: the volume work is scripted.
"""The folders are real small archives whose first member is loaf.json; Docker answers come from fakes."""

import asyncio
import gzip
import importlib.util
import io
import json
import subprocess
import tarfile
import tempfile
import threading
from dataclasses import replace
import unittest
from pathlib import Path
from unittest import mock

from loaf import accounts, backups, cli, commands, store, system, transfer
from tests.test_commands import FakeEngine as CommandEngine, Recorder

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None
if HAS_AIOHTTP:
    from aiohttp.test_utils import TestClient, TestServer
    from loaf import guard

NAME = "20261220-1015_local-ai-ferry"
SHA = "0" * 64


def manifest(types=("config", "luntu"), **changes):
    items = []
    for kind in types:
        item = {"type": kind, "members": [{"path": f"{kind}.tar", "size": 100, "sha256": SHA}], "bytes": 100}
        if kind == "images":
            item["images"] = ["loaf/ollama-offline:latest", "loaf/open-webui:latest"]
        items.append(item)
    return {"format": transfer.ARCHIVE_FORMAT, "version": transfer.ARCHIVE_VERSION, "created": "2026-12-20T10:15:00+00:00",
            "loaf": "0.0.0", "deployment": "", "items": items, **changes}


def write_backup(directory: Path, name=NAME, data=None, launcher=True) -> Path:
    folder = directory / name
    folder.mkdir(parents=True)
    payload = json.dumps(data or manifest()).encode()
    with gzip.open(folder / f"{name}.tar.gz", "wb") as compressed, tarfile.open(fileobj=compressed, mode="w|") as tar:
        info = tarfile.TarInfo(transfer.MANIFEST)
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
    if launcher:
        (folder / transfer.LAUNCHER).write_bytes(transfer.EXECUTABLE_HEADER + transfer.PAYLOAD_MARKER)
    return folder


class BackupFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="loaf-backups-")
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name) / "project"
        self.project.mkdir()
        self.arguments = ["--project-dir", str(self.project), "--namespace="]
        self.scope = cli.deployment_scope(self.arguments)
        self.dir = backups.backup_dir(self.scope)
        self.dir.mkdir(parents=True, exist_ok=True)


class ListingTests(BackupFixture):
    def test_a_backup_is_listed_from_its_manifest_without_hashing_the_archive(self):
        write_backup(self.dir, data=manifest(("config", "images", "luntu", "chats", "terminals")))
        with mock.patch("loaf.transfer.file_digest") as digest:
            listing = backups.listing(self.scope, None)
        digest.assert_not_called()
        self.assertEqual(listing["dir"], str(self.dir))
        self.assertTrue(listing["writable"])
        entry, = listing["backups"]
        self.assertEqual((entry["name"], entry["namespace"], entry["error"], entry["launcher"]),
                         (NAME, "loaf", None, True))
        self.assertEqual(entry["created"], "2026-12-20T10:15:00+00:00")
        self.assertGreater(entry["size"], 100)
        tree = {group["id"]: [leaf["id"] for leaf in group["children"]] for group in entry["parts"]}
        self.assertEqual(tree, {"project": ["config"], "images": ["images"], "volumes": ["chats", "terminals", "luntu"]})
        leaves = backups.leaves(entry["parts"])
        self.assertTrue(all(leaf["default"] and leaf["available"] for leaf in leaves.values()))
        self.assertEqual(leaves["terminals"]["requires"], ["chats"])
        self.assertEqual(leaves["luntu"]["size"], 100)
        self.assertIn("loaf/ollama-offline:latest", leaves["images"]["note"])

    def test_the_newest_comes_first_and_a_backup_without_launcher_says_so(self):
        write_backup(self.dir, "20261201-0900_local-ai-ferry", manifest(created="2026-12-01T09:00:00+00:00"))
        write_backup(self.dir, "20261220-1015_demo_local-ai-ferry", manifest(deployment="demo"), launcher=False)
        names = [(entry["name"], entry["namespace"], entry["launcher"]) for entry in backups.listing(self.scope, None)["backups"]]
        self.assertEqual(names, [("20261220-1015_demo_local-ai-ferry", "loaf-demo", False),
                                 ("20261201-0900_local-ai-ferry", "loaf", True)])

    def test_an_unreadable_folder_is_listed_with_its_reason_and_other_folders_are_not(self):
        broken = self.dir / "20261219-1000_local-ai-ferry"
        broken.mkdir()
        (broken / "x.tar.gz").write_bytes(b"not gzip")
        empty = self.dir / "20261218-1000_local-ai-ferry"
        empty.mkdir()
        write_backup(self.dir, "20261217-1000_local-ai-ferry", data={"format": "other"})
        (self.dir / "notes").mkdir()
        (self.dir / "20261216-1000_local-ai-ferry-old.txt").write_text("file")
        found = {entry["name"]: entry for entry in backups.listing(self.scope, None)["backups"]}
        self.assertEqual(set(found), {broken.name, empty.name, "20261217-1000_local-ai-ferry"})
        for entry in found.values():
            self.assertTrue(entry["error"], entry["name"])
            self.assertEqual(entry["parts"], [])
        self.assertIn("no single loaf archive", found[broken.name]["error"])
        self.assertIn("not a loaf archive", found["20261217-1000_local-ai-ferry"]["error"])

    def test_the_running_command_and_an_unwritable_folder_are_reported(self):
        running = {"id": "7", "type": "backup.create", "title": "Create a backup", "progress": "Saving"}
        self.assertEqual(backups.listing(self.scope, running)["running"], running)
        self.assertIsNone(backups.listing(self.scope, None)["running"])
        with mock.patch("os.access", return_value=False):
            self.assertFalse(backups.listing(self.scope, None)["writable"])
        self.assertEqual(backups.listing(self.scope, None)["backups"], [])

    def test_the_launcher_is_honest(self):
        self.assertFalse(backups.launcher_available(self.scope))
        with mock.patch("loaf.transfer.release_executable", return_value=Path("/x/loaf")):
            self.assertTrue(backups.launcher_available(self.scope))


class TreeTests(BackupFixture):
    def test_the_tree_of_a_new_backup_follows_the_defaults_of_the_deployment(self):
        tree = backups.create_parts(self.scope)
        self.assertEqual([group["id"] for group in tree], ["project", "images", "volumes", "insight"])
        leaves = backups.leaves(tree)
        self.assertEqual([leaf["id"] for leaf in tree[1]["children"]],
                         [f"image:{name}" for name in ("ollama", "open-webui", "open-terminal", "mcpo", "web-search",
                                                       "swift", "insight")])
        self.assertEqual([leaf["id"] for leaf in tree[2]["children"]],
                         ["models", "models-research", "research-datasets", "chats", "terminals", "tools",
                          "models-training", "luntu"])
        self.assertEqual([leaf["id"] for leaf in tree[3]["children"]], ["telemetry"])
        # BAK-5: the packaged defaults leave out the training outputs and the worker image.
        self.assertTrue(leaves["models"]["default"] and leaves["luntu"]["default"] and leaves["image:ollama"]["default"])
        self.assertFalse(leaves["models-training"]["default"])
        self.assertFalse(leaves["image:swift"]["default"])
        # Not a checkout: no source. The services that are off are unavailable with their reason, and never default.
        self.assertFalse(leaves["source"]["available"])
        self.assertIn("checkout", leaves["source"]["reason"])
        self.assertFalse(leaves["source"]["default"])
        self.assertEqual(leaves["terminals"]["requires"], ["chats"])
        for leaf in leaves.values():
            if not leaf["available"]:
                self.assertTrue(leaf["reason"])
                self.assertFalse(leaf["default"])

    def test_a_part_takes_the_part_that_it_needs(self):
        scope = replace(self.scope, settings=replace(self.scope.settings, terminal_server_enabled=True))
        kinds, groups = backups.create_selection(scope, ["terminals", "image:ollama"])
        self.assertEqual(kinds, ("images", "chats", "terminals"))
        self.assertEqual(groups, ("ollama",))
        off = replace(self.scope, settings=replace(self.scope.settings, terminal_server_enabled=False))
        with self.assertRaises(backups.BackupError):
            backups.create_selection(off, ["terminals"])

    def test_selections_refuse_unknown_unavailable_and_empty_parts(self):
        for parts in ([], ["nope"], "config", [3], ["source"]):
            with self.assertRaises(backups.BackupError, msg=str(parts)):
                backups.create_selection(self.scope, parts)
        kinds, groups = backups.create_selection(self.scope, ["luntu", "config", "image:ollama", "image:open-webui"])
        self.assertEqual((kinds, groups), (("config", "images", "luntu"), ("ollama", "open-webui")))
        self.assertEqual(backups.create_selection(self.scope, ["config", "config"])[0], ("config",))

    def test_restoring_offers_only_what_the_archive_holds(self):
        data = manifest(("config", "chats", "terminals", "images"))
        self.assertEqual(backups.restore_selection(data, ["terminals", "config"]), ("config", "chats", "terminals"))
        self.assertEqual(backups.restore_selection(data, ["images"]), ("images",))
        for parts in (["luntu"], ["image:ollama"], [], None):
            with self.assertRaises(backups.BackupError, msg=str(parts)):
                backups.restore_selection(data, parts)

    def test_the_plan_of_a_transfer_follows_its_types(self):
        self.assertFalse(backups.stops_services(["config", "luntu"], restore=False))
        self.assertTrue(backups.stops_services(["chats"], restore=False))
        self.assertFalse(backups.stops_services(["models"], restore=False))
        self.assertTrue(backups.stops_services(["models"], restore=True))
        self.assertTrue(backups.stops_services(["luntu"], restore=True))
        self.assertFalse(backups.stops_services(["config", "images"], restore=True))
        self.assertTrue(backups.pauses_luntu(["luntu"]) and backups.pauses_luntu(["models-research"]))
        self.assertFalse(backups.pauses_luntu(["chats", "models"]))


class NameTests(BackupFixture):
    def test_only_a_direct_real_export_folder_of_the_backup_directory_is_a_backup(self):
        folder = write_backup(self.dir)
        self.assertEqual(backups.folder_of(self.scope, NAME), folder)
        outside = Path(self.temp.name) / "20261220-1015_local-ai-ferry"
        outside.mkdir()
        (self.dir / "20261219-1015_local-ai-ferry").symlink_to(outside)
        (self.dir / "20261218-1015_local-ai-ferry").write_text("a file")
        for name in ("../" + NAME, f"{NAME}/..", "/etc", "..", ".", "", None, 5, "exports", f"sub/{NAME}",
                     "20261219-1015_local-ai-ferry", "20261218-1015_local-ai-ferry", "20261217-1015_local-ai-ferry",
                     NAME + "\n", ".deleting-" + NAME):
            with self.assertRaises(backups.BackupError, msg=repr(name)):
                backups.folder_of(self.scope, name)

    def test_deleting_removes_the_folder_and_nothing_else(self):
        keep = write_backup(self.dir, "20261201-0900_local-ai-ferry")
        write_backup(self.dir)
        backups.delete_folder(self.scope, NAME)
        self.assertEqual(sorted(path.name for path in self.dir.iterdir()), [keep.name])
        with self.assertRaises(backups.BackupError):
            backups.delete_folder(self.scope, NAME)
        with self.assertRaises(backups.BackupError):
            backups.delete_folder(self.scope, "../project")
        self.assertTrue(self.project.is_dir())


class CommandTests(BackupFixture):
    def setUp(self):
        super().setUp()
        self.store = store.Store(str(Path(self.temp.name) / "loaf.db"))
        self.addCleanup(self.store.close)
        self.engine = CommandEngine()
        self.runtime = commands.Runtime(self.arguments, self.store, self.engine)
        self.view = system.View(self.scope, self.store, self.engine)

    def test_creating_validates_the_parts_and_previews_the_plan(self):
        body = {"type": "backup.create", "parts": ["luntu", "config", "image:ollama"]}
        normalized = commands.normalize("backup.create", body, self.view)
        self.assertEqual(normalized, {"parts": ["config", "luntu", "image:ollama"]})
        preview = commands.preview_result("backup.create", normalized, self.view)
        self.assertEqual(preview["title"], "Create a backup?")
        self.assertEqual(preview["verb"], "Create backup")
        self.assertFalse(preview["danger"])
        self.assertIn(str(self.dir), preview["text"])
        self.assertIn("Settings, Luntu, images (Ollama)", preview["text"])
        self.assertIn("No service needs to stop.", preview["text"])
        self.assertIn("Luntu pauses", preview["text"])
        self.assertIn("no standalone launcher", preview["text"])
        for parts in ([], ["nope"], ["source"], None, "config"):
            with self.assertRaises(commands.CommandError, msg=str(parts)):
                commands.normalize("backup.create", {"parts": parts}, self.view)
        with mock.patch("os.access", return_value=False), self.assertRaises(commands.CommandError):
            commands.normalize("backup.create", body, self.view)

    def test_the_preview_names_the_services_that_stop(self):
        self.engine.containers_data = [{"Labels": {"com.docker.compose.project": "loaf",
                                                   "com.docker.compose.service": "open-webui"},
                                        "State": "running", "Status": "Up 1 minute"}]
        preview = commands.build_preview("backup.create", {"parts": ["chats"]}, system.View(
            self.scope, self.store, self.engine))
        self.assertIn("It stops Open WebUI and starts them again afterwards.", preview["text"])
        self.assertEqual(preview["docker"][0], "docker compose stop open-webui")

    def test_restoring_validates_the_folder_and_the_parts_against_the_archive(self):
        write_backup(self.dir, data=manifest(("config", "chats", "terminals", "luntu")))
        body = {"type": "backup.restore", "name": NAME, "parts": ["terminals"]}
        normalized = commands.normalize("backup.restore", body, self.view)
        self.assertEqual(normalized, {"name": NAME, "parts": ["chats", "terminals"]})
        preview = commands.preview_result("backup.restore", normalized, self.view)
        self.assertEqual(preview["title"], f"Restore {NAME}?")
        self.assertTrue(preview["danger"])
        self.assertIn("replaces Chats, Terminal files", preview["text"])
        for change in ({"name": "../x"}, {"name": None}, {"name": "20250101-0000_local-ai-ferry"},
                       {"parts": ["models"]}, {"parts": []}, {"parts": ["image:ollama"]}):
            with self.assertRaises(commands.CommandError, msg=str(change)):
                commands.normalize("backup.restore", {**body, **change}, self.view)

    def test_a_backup_of_another_namespace_restores_only_portable_types(self):
        write_backup(self.dir, data=manifest(("config", "models", "chats"), deployment="other"))
        with self.assertRaises(commands.CommandError):
            commands.normalize("backup.restore", {"name": NAME, "parts": ["config"]}, self.view)
        self.assertEqual(commands.normalize("backup.restore", {"name": NAME, "parts": ["models"]}, self.view)["parts"],
                         ["models"])

    def test_an_unreadable_backup_cannot_be_restored(self):
        folder = self.dir / NAME
        folder.mkdir()
        (folder / "x.tar.gz").write_bytes(b"junk")
        with self.assertRaises(commands.CommandError):
            commands.normalize("backup.restore", {"name": NAME, "parts": ["config"]}, self.view)
        # It can still be deleted.
        self.assertEqual(commands.normalize("backup.delete", {"name": NAME}, self.view), {"name": NAME})

    def test_deleting_validates_the_name_and_removes_the_folder(self):
        write_backup(self.dir)
        for name in ("../project", "nope", None, "20250101-0000_local-ai-ferry"):
            with self.assertRaises(commands.CommandError, msg=str(name)):
                commands.normalize("backup.delete", {"name": name}, self.view)
        normalized = commands.normalize("backup.delete", {"name": NAME}, self.view)
        preview = commands.preview_result("backup.delete", normalized, self.view)
        self.assertTrue(preview["danger"])
        self.assertEqual(preview["title"], f"Delete {NAME}?")
        commands.run("backup.delete", normalized, self.runtime, Recorder())
        self.assertFalse((self.dir / NAME).exists())
        with self.assertRaises(commands.CommandError):
            commands.run("backup.delete", normalized, self.runtime, Recorder())

    def test_creating_exports_the_selection_around_a_pause_and_starts_the_services_again(self):
        calls = []

        def export(args, scope, *, compose, selected, steps, mcpo_path, groups):
            calls.append((args.backup_dir, selected, groups, self.runtime.pause.status()["restoring"],
                          transfer._paused_services))
            return 0

        with (mock.patch.object(cli, "export_command", side_effect=export),
              mock.patch.object(cli, "running_services", return_value={"ollama", "webui", "luntu"}),
              mock.patch.object(cli, "stop_command") as stop, mock.patch.object(cli, "start_command") as start):
            commands.run("backup.create", {"parts": ["chats", "luntu", "image:ollama"]}, self.runtime, Recorder())
        backup_dir, selected, groups, paused, tolerated = calls[0]
        self.assertEqual((backup_dir, selected, groups), (self.dir, ("images", "chats", "luntu"), ("ollama",)))
        self.assertTrue(paused)
        self.assertIn("luntu-guard", tolerated)
        # Chats stop every chat service but never Luntu, and the ones that ran start again.
        self.assertEqual(stop.call_args.args[3], ["ollama", "webui"])
        self.assertEqual(start.call_args.args[3], ["ollama", "webui"])
        self.assertFalse(self.runtime.pause.status()["restoring"])
        self.assertEqual(self.runtime.pause.status()["result"], "done")
        self.assertEqual(transfer._paused_services, frozenset())

    def test_a_failed_export_still_starts_the_services_and_ends_the_pause(self):
        with (mock.patch.object(cli, "export_command", side_effect=transfer.TransferError("disk full")),
              mock.patch.object(cli, "running_services", return_value={"webui"}),
              mock.patch.object(cli, "stop_command"), mock.patch.object(cli, "start_command") as start):
            with self.assertRaises(transfer.TransferError):
                commands.run("backup.create", {"parts": ["chats", "luntu"]}, self.runtime, Recorder())
        start.assert_called_once()
        status = self.runtime.pause.status()
        self.assertEqual((status["restoring"], status["result"], status["error"]), (False, "failed", "disk full"))

    def test_a_backup_without_research_data_neither_pauses_nor_stops(self):
        seen = []
        with (mock.patch.object(cli, "export_command", side_effect=lambda *a, **k: seen.append(
                self.runtime.pause.status()["restoring"]) or 0),
              mock.patch.object(cli, "running_services") as running, mock.patch.object(cli, "stop_command") as stop):
            commands.run("backup.create", {"parts": ["config"]}, self.runtime, Recorder())
        self.assertEqual(seen, [False])
        running.assert_not_called()
        stop.assert_not_called()

    def test_restoring_replaces_the_selected_types_while_luntu_is_paused(self):
        write_backup(self.dir, data=manifest(("config", "luntu", "chats")))
        seen = []

        def restore(project, archive, kinds, **options):
            seen.append((project, kinds, options["replace"], self.runtime.pause.status()["restoring"]))
            return transfer.RestoredBackup(kinds, None)

        with (mock.patch.object(transfer, "restore", side_effect=restore),
              mock.patch.object(cli, "running_services", return_value={"ollama", "runner", "luntu"}),
              mock.patch.object(cli, "stop_command") as stop, mock.patch.object(cli, "start_command") as start):
            commands.run("backup.restore", {"name": NAME, "parts": ["luntu", "chats"]}, self.runtime, Recorder())
        self.assertEqual(seen, [(self.project, ("chats", "luntu"), True, True)])
        self.assertEqual(stop.call_args.args[3], ["ollama", "runner"])
        self.assertEqual(start.call_args.args[3], ["ollama", "runner"])
        self.assertEqual(self.runtime.pause.status()["result"], "done")

    def test_a_restore_that_fails_ends_the_pause_with_the_error_and_starts_the_services(self):
        write_backup(self.dir, data=manifest(("config", "luntu")))
        with (mock.patch.object(transfer, "restore", side_effect=transfer.TransferError("volume in use")),
              mock.patch.object(cli, "running_services", return_value={"webui"}),
              mock.patch.object(cli, "stop_command"), mock.patch.object(cli, "start_command") as start):
            with self.assertRaises(transfer.TransferError):
                commands.run("backup.restore", {"name": NAME, "parts": ["luntu"]}, self.runtime, Recorder())
        start.assert_called_once()
        status = self.runtime.pause.status()
        self.assertEqual((status["result"], status["error"]), ("failed", "volume in use"))


class PauseTests(unittest.TestCase):
    def test_a_transfer_waits_for_luntu_to_acknowledge_and_for_its_return(self):
        pause = backups.Pause()
        pause.poll()
        events = []

        def luntu():
            while not pause.poll()["paused"]:
                pass
            events.append("paused")
            pause.acknowledge(True)
            while pause.poll()["paused"]:
                pass
            events.append("resumed")
            pause.acknowledge(False)

        thread = threading.Thread(target=luntu)
        thread.start()
        with pause.hold("Restoring x"):
            events.append("working")
            pause.progress("Replacing")
            self.assertEqual(pause.status(), {"restoring": True, "title": "Restoring x", "progress": "Replacing",
                                              "result": None, "error": None})
        thread.join(5)
        self.assertEqual(events, ["paused", "working", "resumed"])
        self.assertEqual(pause.status(), {"restoring": False, "title": None, "progress": None, "result": "done",
                                          "error": None})

    def test_a_luntu_that_does_not_ask_is_not_waited_for(self):
        pause = backups.Pause()
        with pause.hold("x"):
            self.assertTrue(pause.status()["restoring"])
        self.assertEqual(pause.status()["result"], "done")

    def test_a_luntu_that_asks_but_does_not_acknowledge_stops_the_transfer_before_it_starts(self):
        now = [0.0]

        def sleep(seconds):
            now[0] += seconds
            pause.poll()

        pause = backups.Pause(clock=lambda: now[0], sleep=sleep)
        pause.poll()
        ran = []
        with self.assertRaises(backups.BackupError):
            with pause.hold("x", limit=3):
                ran.append(1)
        self.assertEqual(ran, [])
        status = pause.status()
        self.assertEqual((status["restoring"], status["result"]), (False, "failed"))
        self.assertIn("did not pause", status["error"])

    def test_the_next_transfer_forgets_the_last_result(self):
        pause = backups.Pause()
        with self.assertRaises(RuntimeError):
            with pause.hold("x"):
                raise RuntimeError("boom")
        self.assertEqual(pause.status()["error"], "boom")
        with pause.hold("y"):
            self.assertEqual((pause.status()["result"], pause.status()["error"]), (None, None))


class TransferReplaceTests(unittest.TestCase):
    def test_a_service_container_of_luntu_does_not_block_a_paused_transfer(self):
        listing = b"research-ui\nluntu-guard\n"
        with mock.patch("subprocess.check_output", return_value=listing):
            with self.assertRaises(transfer.TransferError):
                transfer.require_inactive_volume(Path("."), "loaf-luntu")
            with transfer.paused_services(("research-ui", "luntu-guard")):
                transfer.require_inactive_volume(Path("."), "loaf-luntu")
            with transfer.paused_services(("research-ui",)), self.assertRaises(transfer.TransferError):
                transfer.require_inactive_volume(Path("."), "loaf-luntu")
        # A container that is not Compose's has no service label and always blocks.
        with mock.patch("subprocess.check_output", return_value=b"\n"), transfer.paused_services(("research-ui",)):
            with self.assertRaises(transfer.TransferError):
                transfer.require_inactive_volume(Path("."), "loaf-luntu")
        self.assertEqual(transfer._paused_services, frozenset())

    def test_replacing_clears_only_the_luntu_folders_keeps_subpath_folders_and_merges_its_archive(self):
        with mock.patch("subprocess.run") as run:
            transfer.clear_volume(Path("."), "loaf", "loaf-luntu", transfer.LUNTU_FOLDERS)
            transfer.clear_volume(Path("."), "loaf", "loaf-chats")
            transfer.clear_volume(Path("."), "loaf", "loaf-models-training")
        luntu_call, chats_call, training_call = (call.args[0] for call in run.call_args_list)
        self.assertEqual(luntu_call[-3:], ["paths", *transfer.LUNTU_FOLDERS])
        self.assertEqual(chats_call[-2:], ["loaf-clear-volume", "all"])
        # Luntu mounts the ui folder of the training volume as a subpath: the folder stays, its contents go.
        self.assertEqual(training_call[-2:], ["all", "ui"])
        merge = transfer.volume_command(restore=True, namespace="loaf", volumes={"loaf-luntu": "data"}, merge=True)
        self.assertIn(transfer.RESTORE_MERGE, merge)
        self.assertNotIn(transfer.RESTORE_VOLUMES, merge)

    def test_the_clear_script_keeps_the_identity_of_a_mounted_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "ui" / "run").mkdir(parents=True)
            (root / "ui" / "run" / "f").write_text("x")
            (root / "other").mkdir()
            (root / "other" / "g").write_text("y")
            (root / ".hidden").write_text("z")
            script = transfer.CLEAR_VOLUME.replace("cd /volume", f"cd {folder}")
            inode = (root / "ui").stat().st_ino
            subprocess.run(["/bin/sh", "-c", script, "x", "all", "ui"], check=True)
            self.assertEqual(sorted(path.name for path in root.iterdir()), ["ui"])
            self.assertEqual(list((root / "ui").iterdir()), [])
            self.assertEqual((root / "ui").stat().st_ino, inode)
            (root / "ledger").mkdir()
            (root / "ledger" / "luntu.db").write_text("db")
            (root / "settings").mkdir()
            (root / "settings" / "accounts.json").write_text("[]")
            (root / "settings" / "loaf.db").write_text("keep")
            inode = (root / "ledger").stat().st_ino
            subprocess.run(["/bin/sh", "-c", script, "x", "paths", *transfer.LUNTU_FOLDERS], check=True)
            self.assertEqual(list((root / "ledger").iterdir()), [])
            self.assertEqual((root / "ledger").stat().st_ino, inode)
            self.assertEqual(sorted(path.name for path in (root / "settings").iterdir()), ["loaf.db"])

    def test_a_replacing_restore_accepts_a_volume_with_data_and_a_normal_one_refuses_it(self):
        archive = mock.Mock(items={})
        with (mock.patch.object(transfer, "existing_volume", return_value={"Name": "v"}),
              mock.patch.object(transfer, "require_inactive_volume"), mock.patch.object(transfer, "local_image", return_value=True),
              mock.patch("subprocess.check_output", return_value=b"/volume/ledger\n")):
            self.assertEqual(transfer.replaceable_volume(Path("."), "loaf", "loaf-chats"), {"Name": "v"})
            with self.assertRaises(transfer.TransferError):
                transfer.require_empty_volume(Path("."), "loaf", "loaf-chats")
        del archive


@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the guard tests.")
class GuardBackupTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="loaf-guard-backups-")
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name) / "project"
        self.project.mkdir()
        self.store = store.Store(str(Path(self.temp.name) / "loaf.db"))
        self.addCleanup(self.store.close)
        self.store.set_secrets({guard.GATE_KEY: "gate-secret", guard.GUARD_KEY: "guard-secret"})
        for name, permissions in {"admin": list(accounts.ALL), "viewer": ["s.view", "r.all"],
                                  "operator": ["s.view", "s.services"], "nobody": []}.items():
            self.store.add_account(name, accounts.hash_password(f"{name}-pass-123", n=1024), permissions)
        self.runtime = commands.Runtime(["--project-dir", str(self.project), "--namespace="], self.store, CommandEngine())
        self.guard = guard.Guard(self.runtime)
        self.dir = backups.backup_dir(self.runtime.scope())
        self.dir.mkdir(parents=True)
        write_backup(self.dir)
        self.client = TestClient(TestServer(guard.make_app(self.guard)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    def headers(self, account=None, key="guard-secret"):
        return {"Authorization": f"Bearer {key}", **({"X-Loaf-Account": account} if account else {})}

    async def call(self, method, path, *, account="admin", key="guard-secret", body=None):
        return await self.client.request(method, path, headers=self.headers(account, key), json=body)

    async def test_the_view_needs_s_view_and_lists_the_folders_and_the_tree(self):
        answer = await self.call("GET", "/system/backups")
        self.assertEqual(answer.status, 200)
        data = await answer.json()
        self.assertEqual(set(data), {"dir", "writable", "launcher", "parts", "backups", "running"})
        self.assertEqual([entry["name"] for entry in data["backups"]], [NAME])
        self.assertEqual([group["id"] for group in data["parts"]], ["project", "images", "volumes", "insight"])
        self.assertIsNone(data["running"])
        self.assertEqual((await self.call("GET", "/system/backups", account="viewer")).status, 200)
        self.assertEqual((await self.call("GET", "/system/backups", account="nobody")).status, 403)
        self.assertEqual((await self.call("GET", "/system/backups", key="wrong")).status, 401)

    async def test_the_view_reports_the_running_backup_command(self):
        self.store.add_command("admin", "backup.create", {"parts": ["config"]}, "Create a backup", [], "running")
        data = await (await self.call("GET", "/system/backups")).json()
        self.assertEqual(data["running"]["type"], "backup.create")
        self.assertEqual(data["running"]["title"], "Create a backup")

    async def test_the_commands_need_x_backups_and_a_valid_body(self):
        for account in ("operator", "viewer", "nobody"):
            for kind in ("backup.create", "backup.restore", "backup.delete"):
                answer = await self.call("POST", "/system/commands/preview", account=account, body={"type": kind})
                self.assertEqual(answer.status, 403, (account, kind))
                self.assertIn("x.backups", (await answer.json())["error"])
        denied = await self.call("POST", "/system/commands", account="operator", body={"type": "backup.delete", "name": NAME})
        self.assertEqual(denied.status, 403)
        self.assertTrue((self.dir / NAME).is_dir())
        refused = await self.call("POST", "/system/commands", body={"type": "backup.delete", "name": "../project"})
        self.assertEqual(refused.status, 409)
        self.assertTrue(self.project.is_dir())
        preview = await self.call("POST", "/system/commands/preview", body={"type": "backup.delete", "name": NAME})
        self.assertEqual(preview.status, 200)
        self.assertEqual((await preview.json())["title"], f"Delete {NAME}?")

    async def test_a_delete_runs_as_a_typed_command_and_one_backup_command_runs_at_a_time(self):
        started = await self.call("POST", "/system/commands", body={"type": "backup.delete", "name": NAME})
        self.assertEqual(started.status, 202)
        for _ in range(100):
            row = self.store.command(int((await started.json())["id"]))
            if row["status"] in ("done", "failed"):
                break
            await asyncio.sleep(0.05)
        self.assertEqual(row["status"], "done", row)
        self.assertFalse((self.dir / NAME).exists())
        # While one is queued or running, a second one is refused and logged as refused.
        self.store.add_command("admin", "backup.create", {"parts": ["config"]}, "Create a backup", [], "running")
        write_backup(self.dir)
        for kind, body in (("backup.delete", {"name": NAME}), ("backup.create", {"parts": ["config"]})):
            answer = await self.call("POST", "/system/commands", body={"type": kind, **body})
            self.assertEqual(answer.status, 409, kind)
            self.assertIn("Another backup command", (await answer.json())["error"])
        self.assertTrue((self.dir / NAME).is_dir())
        # Other commands are not blocked by it.
        self.assertNotEqual((await self.call("POST", "/system/commands/preview",
                                             body={"type": "service.stop", "service": "telemetry"})).status, 409)

    async def test_luntu_polls_the_pause_with_the_guard_key_alone(self):
        answer = await self.call("GET", "/pause", account=None)
        self.assertEqual(answer.status, 200)
        self.assertEqual((await answer.json())["paused"], False)
        self.assertEqual((await self.call("GET", "/pause", account=None, key="gate-secret")).status, 401)
        self.assertEqual((await self.call("POST", "/pause/ack", account=None, body={"paused": True})).status, 200)
        self.assertTrue(self.runtime.pause._acknowledged)

    async def test_the_restore_status_is_for_the_gate_and_needs_no_account(self):
        idle = {"restoring": False, "title": None, "progress": None, "result": None, "error": None}
        answer = await self.call("GET", "/auth/restore-status", account=None, key="gate-secret")
        self.assertEqual((answer.status, await answer.json()), (200, idle))
        self.assertEqual((await self.call("GET", "/auth/restore-status", account=None, key="guard-secret")).status, 401)
        self.assertEqual((await self.call("GET", "/auth/restore-status", account=None, key="")).status, 401)
        with self.runtime.pause.hold("Restoring x"):
            self.runtime.pause.progress("Replacing")
            data = await (await self.call("GET", "/auth/restore-status", account=None, key="gate-secret")).json()
            self.assertEqual(data, {"restoring": True, "title": "Restoring x", "progress": "Replacing",
                                    "result": None, "error": None})
        data = await (await self.call("GET", "/auth/restore-status", account=None, key="gate-secret")).json()
        self.assertEqual((data["restoring"], data["result"]), (False, "done"))


class PermissionTests(unittest.TestCase):
    def test_backups_are_a_sensitive_permission_that_needs_the_system_view(self):
        permission = accounts.PERMISSIONS["x.backups"]
        self.assertEqual((permission.label, permission.help, permission.needs),
                         ("Back up and restore", "Restoring replaces data", "s.view"))
        sensitive = dict(accounts.GROUPS)["Sensitive"]
        self.assertIn(permission, sensitive)
        self.assertIn("x.backups", dict((name, members) for name, members, _ in accounts.ROLES)["Administrator"])
        self.assertFalse(any("x.backups" in members for name, members, _ in accounts.ROLES if name != "Administrator"))


if __name__ == "__main__":
    unittest.main()
