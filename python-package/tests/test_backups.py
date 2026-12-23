# tests/test_backups.py - Luntu's Backups page (CTL-14): the listing, the tree of parts, the typed commands, the guard's HTTP
# contract and the pause. No Docker daemon is needed: the volume work is scripted.
"""The folders are real small archives whose first member is loaf.json; Docker answers come from fakes."""

import asyncio
from contextlib import ExitStack, contextmanager, redirect_stderr, redirect_stdout
import gzip
import importlib.util
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import threading
from dataclasses import replace
import unittest
from pathlib import Path
from unittest import mock

from loaf import accounts, actor, assets, backups, cli, commands, config, locks, luntu, store, system, transfer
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
        (self.project / "config").mkdir()
        (self.project / "config/luntu.ini").write_text("[transfer]\nbackup_dir = exports\n", encoding="utf-8")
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
        details = entry["details"]
        self.assertEqual((details["loaf"], details["client"], details["version"], details["archive"],
                          details["files"], details["bytes"]),
                         ("0.0.0", None, transfer.ARCHIVE_VERSION, f"{NAME}.tar.gz", 5, 500))
        self.assertEqual([item["type"] for item in details["items"]],
                         ["config", "images", "luntu", "chats", "terminals"])
        images = next(item for item in details["items"] if item["type"] == "images")
        self.assertEqual([image["tag"] for image in images["images"]],
                         ["loaf/ollama-offline:latest", "loaf/open-webui:latest"])
        self.assertEqual(images["members"], [{"path": "images.tar", "size": 100}])
        self.assertEqual(details["launcher"], None)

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
        with mock.patch("loaf.transfer.release_executable", side_effect=transfer.TransferError("none")):
            self.assertFalse(backups.launcher_available(self.scope))
        with mock.patch("loaf.transfer.release_executable", return_value=Path("/x/loaf")):
            self.assertTrue(backups.launcher_available(self.scope))


class InspectionTests(BackupFixture):
    def test_inspect_folder_reports_parts_size_created_launcher_and_details(self):
        folder = write_backup(self.dir, data=manifest(("config", "images", "luntu", "chats", "terminals")))
        info = backups.inspect_path(folder, 5)
        self.assertEqual((info["kind"], info["name"], info["error"]), ("folder", NAME, None))
        self.assertEqual(info["path"], str(folder))
        self.assertEqual(info["created"], "2026-12-20T10:15:00+00:00")
        self.assertIn("T", info["modified"])
        self.assertIn("T", info["archive_mtime"])
        self.assertGreater(info["size"], 0)
        self.assertEqual((info["namespace"], info["launcher"]), ("loaf", True))
        self.assertEqual([group["id"] for group in info["parts"]], ["project", "images", "volumes"])
        self.assertEqual([item["type"] for item in info["details"]["items"]],
                         ["config", "images", "luntu", "chats", "terminals"])
        self.assertEqual(info["details"]["archive"], f"{NAME}.tar.gz")

    def test_inspect_archive_file_reports_the_same_parts_and_its_own_size(self):
        folder = write_backup(self.dir, data=manifest(("config", "luntu")))
        archive = sorted(folder.glob("*.tar.gz"))[0]
        info = backups.inspect_path(archive, 5)
        self.assertEqual((info["kind"], info["name"], info["path"]), ("archive", archive.name, str(archive)))
        self.assertEqual(info["size"], archive.stat().st_size)
        self.assertEqual(info["created"], "2026-12-20T10:15:00+00:00")
        self.assertFalse(info["launcher"])
        self.assertEqual([item["type"] for item in info["details"]["items"]], ["config", "luntu"])
        self.assertEqual(info["details"]["archive_size"], archive.stat().st_size)

    def test_inspect_refuses_missing_paths_broken_folders_and_unseen_host_paths(self):
        with self.assertRaises(backups.BackupError, msg="missing"):
            backups.inspect_path(self.dir / "missing", 5)
        empty = self.dir / "empty"
        empty.mkdir()
        with self.assertRaises(backups.BackupError, msg="empty"):
            backups.inspect_path(empty, 5)
        for selection in (Path("relative"), Path("/media/usb/export")):
            with self.assertRaises(backups.BackupError, msg=str(selection)) as caught:
                backups.inspect_host_path(selection, 5)
            self.assertEqual(str(caught.exception), f"No such export or backup: {selection}.")

    def test_inspect_host_path_reads_a_visible_path_without_a_helper(self):
        folder = write_backup(self.dir)
        info = backups.inspect_host_path(folder, 5)
        self.assertEqual((info["kind"], info["name"], info["namespace"]), ("folder", NAME, "loaf"))

    def test_cli_inspect_prints_the_report_without_a_project(self):
        folder = write_backup(self.dir)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli.main(["inspect", str(folder)]), 0)
        self.assertIn("Export inspection", output.getvalue())
        self.assertIn("Settings", output.getvalue())
        self.assertIn("2026-12-20T10:15:00+00:00", output.getvalue())

    def test_report_inspection_prints_parts_sizes_dates_and_launcher(self):
        folder = write_backup(self.dir)
        text = backups.report_inspection(backups.inspect_path(folder, 5))
        for expected in ("Export inspection", str(folder), "export folder", "Created", "2026-12-20T10:15:00+00:00",
                         "Archive size", "Deployment", "Loaf version", "Launcher", "present", "Parts", "Settings",
                         "Luntu", "Total"):
            self.assertIn(expected, text)


class TreeTests(BackupFixture):
    def test_the_tree_of_a_new_backup_follows_the_defaults_of_the_deployment(self):
        tree = backups.create_parts(self.scope)
        self.assertEqual([group["id"] for group in tree], ["project", "images", "volumes"])
        leaves = backups.leaves(tree)
        self.assertEqual([leaf["id"] for leaf in tree[1]["children"]],
                         [f"image:{name}" for name in ("ollama", "open-webui", "open-terminal", "mcpo", "web-search",
                                                       "swift", "insight")])
        self.assertEqual([leaf["id"] for leaf in tree[2]["children"]],
                         ["models", "models-research", "research-datasets", "chats", "terminals", "tools",
                          "models-training", "luntu", "telemetry"])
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

    def test_the_sized_tree_measures_project_images_and_volumes(self):
        images = {tag: {"id": "sha256:x", "size": 1000, "layers": 2}
                  for tags in transfer.image_groups(self.scope.settings, self.scope.namespace).values() for tag in tags}
        stats = {kind: {"files": 1, "bytes": index * 100}
                 for index, kind in enumerate(("models", "models-research", "research-datasets", "chats", "terminals",
                                               "tools", "models-training", "luntu"), start=1)}
        with mock.patch.object(transfer, "image_details", return_value=images), \
                mock.patch.object(transfer, "volume_stats", return_value=stats), \
                mock.patch.object(transfer, "entry_stats", return_value={"files": 2, "bytes": 50}), \
                mock.patch.object(transfer, "config_entries", return_value=[]), \
                mock.patch.object(transfer, "installer_entries", return_value=[]), \
                mock.patch.object(transfer, "source_entries", return_value=[]):
            leaves = backups.leaves(backups.create_parts(self.scope, sizes=True))
        self.assertEqual((leaves["config"]["size"], leaves["installers"]["size"], leaves["source"]["size"]),
                         (50, 50, 50))
        # ollama has two tags and every tag measures 1000 bytes.
        self.assertEqual(leaves["image:ollama"]["size"], 2000)
        self.assertEqual(leaves["chats"]["size"], 400)
        self.assertEqual(leaves["luntu"]["size"], 800)
        self.assertIsNone(backups.leaves(backups.create_parts(self.scope))["chats"]["size"])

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
        # What is asked before a restore promises only what happens to these types.
        self.assertIn("Chats is moved aside", backups.replacement_text(["chats"]))
        for kinds in (["config"], ["images"], ["source", "models"]):
            text = backups.replacement_text(kinds)
            self.assertNotIn("moved aside", text)
            self.assertIn("not put back", text)
        text = backups.replacement_text(["luntu", "config"])
        self.assertTrue("moved aside" in text and "not put back" in text and text.endswith("The secrets of this deployment stay."))
        self.assertTrue(backups.pauses_luntu(["luntu"]))
        self.assertFalse(backups.pauses_luntu(["models-research"]) or backups.pauses_luntu(["luntu"], restore=False))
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
        with mock.patch("loaf.transfer.release_executable", side_effect=transfer.TransferError("none")):
            preview = commands.preview_result("backup.create", normalized, self.view)
        self.assertEqual(preview["title"], "Export?")
        self.assertEqual(preview["verb"], "Export")
        self.assertFalse(preview["danger"])
        self.assertIn(str(self.dir), preview["text"])
        self.assertIn("Settings, Luntu, images (Ollama)", preview["text"])
        self.assertIn("No service needs to stop.", preview["text"])
        self.assertIn("no standalone launcher", preview["text"])
        self.assertNotIn("Luntu pauses", preview["text"])
        for parts in ([], ["nope"], ["source"], None, "config"):
            with self.assertRaises(commands.CommandError, msg=str(parts)):
                commands.normalize("backup.create", {"parts": parts}, self.view)
        with mock.patch("os.access", return_value=False), self.assertRaises(commands.CommandError) as refused:
            commands.normalize("backup.create", body, self.view)
        for text in (str(self.dir), "--backup-dir", "[transfer] backup_dir"):
            self.assertIn(text, str(refused.exception))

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
        self.assertFalse(preview["danger"])
        self.assertEqual(preview["replaces"], [{"label": "Chats", "size": "100 B"},
                                               {"label": "Terminal files", "size": "100 B"}])
        self.assertIn("moved aside", preview["text"])
        luntu_preview = commands.preview_result(
            "backup.restore", commands.normalize("backup.restore", {**body, "parts": ["luntu"]}, self.view), self.view)
        self.assertIn({"label": "Luntu", "size": "100 B"}, luntu_preview["replaces"])
        self.assertIn("The secrets of this deployment stay.", luntu_preview["text"])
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

    def test_creating_exports_the_selection_without_pausing_luntu_and_starts_the_services_again(self):
        calls = []

        def export(args, scope, *, compose, selected, steps, mcpo_path, groups, on_progress=None, client=None):
            calls.append((args.backup_dir, selected, groups, self.runtime.pause.status()["restoring"],
                          transfer._paused_services, on_progress is not None, client))
            return 0

        with (mock.patch.object(cli, "export_command", side_effect=export),
              mock.patch.object(cli, "running_services", return_value={"ollama", "webui", "luntu"}),
              mock.patch.object(cli, "stop_command") as stop, mock.patch.object(cli, "start_command") as start):
            commands.run("backup.create", {"parts": ["chats", "luntu", "image:ollama"]}, self.runtime, Recorder())
        backup_dir, selected, groups, paused, tolerated, has_progress, client = calls[0]
        self.assertEqual((backup_dir, selected, groups), (self.dir, ("images", "chats", "luntu"), ("ollama",)))
        self.assertFalse(paused)
        self.assertTrue(has_progress)
        self.assertEqual(client, "luntu")
        self.assertIn("luntu-guard", tolerated)
        # Chats stop every chat service but never Luntu, and the ones that ran start again.
        self.assertEqual(stop.call_args.args[3], ["ollama", "webui"])
        self.assertEqual(start.call_args.args[3], ["ollama", "webui"])
        self.assertFalse(self.runtime.pause.status()["restoring"])
        self.assertEqual(transfer._paused_services, frozenset())

    def test_a_failed_export_still_starts_the_services_and_never_pauses_luntu(self):
        with (mock.patch.object(cli, "export_command", side_effect=transfer.TransferError("disk full")),
              mock.patch.object(cli, "running_services", return_value={"webui"}),
              mock.patch.object(cli, "stop_command"), mock.patch.object(cli, "start_command") as start):
            with self.assertRaises(transfer.TransferError):
                commands.run("backup.create", {"parts": ["chats", "luntu"]}, self.runtime, Recorder())
        start.assert_called_once()
        status = self.runtime.pause.status()
        self.assertEqual((status["restoring"], status["result"], status["error"]), (False, None, None))

    def test_a_backup_without_research_data_neither_pauses_nor_stops(self):
        seen = []
        with (mock.patch.object(cli, "export_command", side_effect=lambda *a, **k: seen.append(
                self.runtime.pause.status()["restoring"]) or 0),
              mock.patch.object(cli, "running_services") as running, mock.patch.object(cli, "stop_command") as stop):
            commands.run("backup.create", {"parts": ["config"]}, self.runtime, Recorder())
        self.assertEqual(seen, [False])
        running.assert_not_called()
        stop.assert_not_called()

    def test_restoring_luntu_passes_a_lock_that_pauses_only_around_its_database_and_holds_the_store_lock(self):
        write_backup(self.dir, data=manifest(("config", "luntu", "chats")))
        seen = []

        def restore(project, archive, kinds, **options):
            with options["luntu_lock"]():
                paused = self.runtime.pause.status()["restoring"]
            seen.append((project, kinds, options["replace"], paused, options["luntu_lock"] is not None,
                         options["database_lock"] is self.runtime.lock))
            return transfer.RestoredBackup(kinds, None)

        with (mock.patch.object(transfer, "restore", side_effect=restore),
              mock.patch.object(cli, "running_services", return_value={"ollama", "runner", "luntu"}),
              mock.patch.object(cli, "stop_command") as stop, mock.patch.object(cli, "start_command") as start):
            commands.run("backup.restore", {"name": NAME, "parts": ["luntu", "chats"]}, self.runtime, Recorder())
        self.assertEqual(seen, [(self.project, ("chats", "luntu"), True, True, True, True)])
        self.assertEqual(stop.call_args.args[3], ["ollama", "runner"])
        self.assertEqual(start.call_args.args[3], ["ollama", "runner"])
        self.assertFalse(self.runtime.pause.status()["restoring"])
        self.assertEqual(self.runtime.pause.status()["result"], "done")

    def test_restoring_without_luntu_passes_no_luntu_lock(self):
        write_backup(self.dir, data=manifest(("models-research",)))
        seen = []

        def restore(project, archive, kinds, **options):
            seen.append(options["luntu_lock"])
            return transfer.RestoredBackup(kinds, None)

        with (mock.patch.object(transfer, "restore", side_effect=restore),
              mock.patch.object(cli, "running_services", return_value={"runner"}),
              mock.patch.object(cli, "stop_command"), mock.patch.object(cli, "start_command")):
            commands.run("backup.restore", {"name": NAME, "parts": ["models-research"]}, self.runtime, Recorder())
        self.assertEqual(seen, [None])
        self.assertIsNone(self.runtime.pause.status()["result"])

    def test_a_restore_that_fails_in_its_luntu_lock_ends_the_pause_with_the_error_and_starts_the_services(self):
        write_backup(self.dir, data=manifest(("config", "luntu")))

        def restore(project, archive, kinds, **options):
            with options["luntu_lock"]():
                raise transfer.TransferError("volume in use")

        with (mock.patch.object(transfer, "restore", side_effect=restore),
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

    def test_replacing_stashes_only_the_luntu_folders_keeps_subpath_folders_and_merges_its_archive(self):
        with mock.patch("subprocess.run") as run:
            transfer.stash_volume(Path("."), "loaf", "loaf-luntu", "stash", transfer.LUNTU_FOLDERS)
            transfer.stash_volume(Path("."), "loaf", "loaf-chats", "stash")
            transfer.stash_volume(Path("."), "loaf", "loaf-models-training", "stash")
            transfer.rollback_volume(Path("."), "loaf", "loaf-chats", "stash")
            transfer.commit_volume(Path("."), "loaf", "loaf-chats", "stash")
        luntu_call, chats_call, training_call, rollback_call, commit_call = (
            call.args[0] for call in run.call_args_list)
        self.assertIn(transfer.STASH_VOLUME, luntu_call)
        self.assertEqual(luntu_call[-4:], ["stash", "paths", *transfer.LUNTU_FOLDERS])
        self.assertIn(transfer.STASH_VOLUME, chats_call)
        self.assertEqual(chats_call[-2:], ["stash", "all"])
        # Luntu mounts the ui folder of the training volume as a subpath: the folder stays, its contents go.
        self.assertEqual(training_call[-3:], ["stash", "all", "ui"])
        self.assertIn(transfer.ROLLBACK_VOLUME, rollback_call)
        self.assertIn(transfer.COMMIT_VOLUME, commit_call)
        self.assertEqual(commit_call[-1], "stash")
        merge = transfer.volume_command(restore=True, namespace="loaf", volumes={"loaf-luntu": "data"}, merge=True)
        self.assertIn(transfer.RESTORE_MERGE, merge)
        self.assertNotIn(transfer.RESTORE_VOLUMES, merge)
        training = transfer.volume_command(restore=True, namespace="loaf",
                                           volumes={"loaf-models-training": "data"})
        self.assertIn("LOAF_KEEP=ui", training)

    def test_the_stash_script_keeps_the_identity_of_a_mounted_folder_and_rolls_back(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "ui" / "run").mkdir(parents=True)
            (root / "ui" / "run" / "f").write_text("x")
            (root / "other").mkdir()
            (root / "other" / "g").write_text("y")
            (root / ".hidden").write_text("z")
            stash, script = ".loaf-restore-test", transfer.STASH_VOLUME.replace("cd /volume", f"cd {folder}")
            rollback = transfer.ROLLBACK_VOLUME.replace("cd /volume", f"cd {folder}")
            inode = (root / "ui").stat().st_ino
            subprocess.run(["/bin/sh", "-c", script, "x", stash, "all", "ui"], check=True)
            self.assertEqual(sorted(path.name for path in root.iterdir()), [stash, "ui"])
            self.assertEqual(list((root / "ui").iterdir()), [])
            self.assertEqual((root / "ui").stat().st_ino, inode)
            # A failed restore writes new data and loses the old contents unless it rolls back.
            (root / "ui" / "new").write_text("new")
            (root / "new-root").write_text("n")
            subprocess.run(["/bin/sh", "-c", rollback, "x", stash, "all", "ui"], check=True)
            self.assertEqual(sorted(path.name for path in root.iterdir()), [".hidden", "other", "ui"])
            self.assertEqual((root / "ui/run/f").read_text(), "x")
            self.assertEqual((root / "other/g").read_text(), "y")
            self.assertEqual((root / ".hidden").read_text(), "z")
            self.assertEqual((root / "ui").stat().st_ino, inode)

            (root / "ledger").mkdir()
            (root / "ledger" / "luntu.db").write_text("db")
            (root / "settings").mkdir()
            (root / "settings" / "accounts.json").write_text("[]")
            (root / "settings" / "loaf.db").write_text("keep")
            (root / "secrets").mkdir()
            (root / "secrets" / "key").write_text("s")
            inode = (root / "ledger").stat().st_ino
            subprocess.run(["/bin/sh", "-c", script, "x", stash, "paths", *transfer.LUNTU_FOLDERS], check=True)
            self.assertEqual(list((root / "ledger").iterdir()), [])
            self.assertEqual((root / "ledger").stat().st_ino, inode)
            self.assertEqual(sorted(path.name for path in (root / "settings").iterdir()), ["loaf.db"])
            (root / "ledger" / "new").write_text("new")
            (root / "settings" / "accounts.json").write_text('["new"]')
            subprocess.run(["/bin/sh", "-c", rollback, "x", stash, "paths", *transfer.LUNTU_FOLDERS], check=True)
            self.assertEqual(sorted(path.name for path in (root / "ledger").iterdir()), ["luntu.db"])
            self.assertEqual((root / "settings" / "accounts.json").read_text(), "[]")
            self.assertEqual((root / "settings" / "loaf.db").read_text(), "keep")
            self.assertEqual((root / "secrets" / "key").read_text(), "s")
            self.assertEqual((root / "ledger").stat().st_ino, inode)
            self.assertFalse((root / stash).exists())

            # A committed restore keeps the new data and removes the hidden folder.
            subprocess.run(["/bin/sh", "-c", script, "x", stash, "all", "ui"], check=True)
            (root / "ui" / "restored").write_text("r")
            for step in (transfer.COMMIT_VOLUME, transfer.DROP_VOLUME):
                subprocess.run(["/bin/sh", "-c", step.replace("cd /volume", f"cd {folder}"), "x", stash], check=True)
            self.assertEqual([path.name for path in root.iterdir()], ["ui"])
            self.assertEqual((root / "ui" / "restored").read_text(), "r")

    def test_a_failed_luntu_restore_stashes_and_rolls_back_inside_the_luntu_lock(self):
        archive = mock.Mock(items={"luntu": {"members": [{"path": transfer.LUNTU_ACCOUNTS}]}},
                            skip_terminal_server=False, skip_mcpo=False, skip_web_search=False,
                            location="bundle")
        targets = transfer.ImportTargets("loaf-chats", "loaf-terminals", None,
                                         {"luntu": {"loaf-luntu": "data"}}, [],
                                         "loaf-tools", False, False, False, [], ["loaf-luntu"])
        events = []

        @contextmanager
        def lock():
            events.append("enter")
            try:
                yield
            finally:
                events.append("exit")

        def stash(project, namespace, name, stash_name, paths=()):
            events.append(("stash", name, tuple(paths)))

        def rollback(project, namespace, name, stash_name, paths=()):
            events.append(("rollback", name, tuple(paths)))

        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            for patcher in (
                mock.patch.object(transfer, "requested_types", return_value=("luntu",)),
                mock.patch.object(transfer, "import_targets", return_value=targets),
                mock.patch.object(transfer, "unpack", return_value=({}, "0" * 64)),
                mock.patch.object(transfer, "check_mcpo_members", return_value=set()),
                mock.patch.object(luntu, "has_store", return_value=False),
                mock.patch.object(transfer, "ensure_compose_volume"),
                mock.patch.object(transfer, "_stashes", return_value=[]),
                mock.patch.object(transfer, "stash_volume", side_effect=stash),
                mock.patch.object(transfer, "rollback_volume", side_effect=rollback),
                mock.patch.object(transfer, "commit_volume"),
                mock.patch.object(transfer, "docker_archive", side_effect=transfer.TransferError("disk full")),
            ):
                stack.enter_context(patcher)
            with self.assertRaises(transfer.TransferError):
                transfer.restore(Path(folder), archive, ("luntu",), namespace="loaf", replace=True,
                                 luntu_lock=lock, database_lock=ExitStack())
        self.assertEqual(events, ["enter", ("stash", "loaf-luntu", transfer.LUNTU_FOLDERS),
                                  ("rollback", "loaf-luntu", transfer.LUNTU_FOLDERS), "exit"])

    def test_a_failed_replacing_restore_rolls_back_the_volumes_and_a_successful_one_commits(self):
        archive = mock.Mock(items={"chats": {"members": []}}, skip_terminal_server=False, skip_mcpo=False,
                            skip_web_search=False, location="bundle")
        targets = transfer.ImportTargets("loaf-chats", "loaf-terminals", None, {}, [], "loaf-tools", False, False, False,
                                         [], ["loaf-chats"])
        def common(stack):
            for patcher in (
                mock.patch.object(transfer, "requested_types", return_value=("chats",)),
                mock.patch.object(transfer, "import_targets", return_value=targets),
                mock.patch.object(transfer, "unpack", return_value=({}, "0" * 64)),
                mock.patch.object(transfer, "check_mcpo_members", return_value=set()),
                mock.patch.object(luntu, "has_store", return_value=False),
                mock.patch.object(transfer, "ensure_compose_volume"),
                mock.patch.object(transfer, "_stashes", return_value=[]),
            ):
                stack.enter_context(patcher)

        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            common(stack)
            stash = stack.enter_context(mock.patch.object(transfer, "stash_volume"))
            rollback = stack.enter_context(mock.patch.object(transfer, "rollback_volume"))
            commit = stack.enter_context(mock.patch.object(transfer, "commit_volume"))
            stack.enter_context(mock.patch.object(transfer, "docker_archive",
                                                  side_effect=transfer.TransferError("disk full")))
            with self.assertRaises(transfer.TransferError):
                transfer.restore(Path(folder), archive, ("chats",), namespace="loaf", replace=True)
            self.assertEqual(stash.call_args.args[1:], ("loaf", "loaf-chats", stash.call_args.args[3], ()))
            self.assertEqual(rollback.call_args.args[1:], ("loaf", "loaf-chats", stash.call_args.args[3], ()))
            commit.assert_not_called()
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            common(stack)
            stash = stack.enter_context(mock.patch.object(transfer, "stash_volume"))
            rollback = stack.enter_context(mock.patch.object(transfer, "rollback_volume"))
            commit = stack.enter_context(mock.patch.object(transfer, "commit_volume"))
            drop = stack.enter_context(mock.patch.object(transfer, "drop_volume"))
            stack.enter_context(mock.patch.object(transfer, "docker_archive"))
            transfer.restore(Path(folder), archive, ("chats",), namespace="loaf", replace=True)
            self.assertTrue(stash.call_args.args[3].startswith(transfer.STASH_PREFIX))
            self.assertEqual(stash.call_args.args[1:], ("loaf", "loaf-chats", stash.call_args.args[3], ()))
            rollback.assert_not_called()
            self.assertEqual(commit.call_args.args[1:], ("loaf", "loaf-chats", stash.call_args.args[3]))
            self.assertEqual(drop.call_args, commit.call_args)

    def test_a_replacing_restore_accepts_a_volume_with_data_and_a_normal_one_refuses_it(self):
        archive = mock.Mock(items={})
        with (mock.patch.object(transfer, "existing_volume", return_value={"Name": "v"}),
              mock.patch.object(transfer, "require_inactive_volume"), mock.patch.object(transfer, "local_image", return_value=True),
              mock.patch("subprocess.check_output", return_value=b"/volume/ledger\n")):
            self.assertEqual(transfer.replaceable_volume(Path("."), "loaf", "loaf-chats"), {"Name": "v"})
            with self.assertRaises(transfer.TransferError):
                transfer.require_empty_volume(Path("."), "loaf", "loaf-chats")
        del archive


class ExportFolderTests(unittest.TestCase):
    """[transfer] backup_dir starts at the data directory of each channel, also for Luntu's guard and the search of import."""

    def test_the_folder_of_each_channel(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name).resolve()
            checkout, portable, system = (root / name for name in ("checkout", "portable", "system"))
            # A system deployment stays one, even with a source tree in its data directory.
            for folder in (checkout, system):
                (folder / "python-package").mkdir(parents=True)
                (folder / "python-package/pyproject.toml").touch()
            portable.mkdir()
            default = config.Settings().backup_dir
            self.assertEqual(default, Path("exports"))
            with mock.patch.object(assets, "system_directories", return_value=(root / "etc", system)):
                for project, data in ((checkout, checkout / "data"), (portable, portable / "data"), (system, system)):
                    for configured, expected in ((default, data / "exports"), (Path("a/b"), data / "a/b"), (root / "disk", root / "disk")):
                        with self.subTest(project=project.name, configured=configured):
                            scope = mock.Mock(project_dir=project, settings=mock.Mock(backup_dir=configured))
                            self.assertEqual(backups.backup_dir(scope), expected)
                            with mock.patch.object(transfer, "latest_backup", return_value=None) as search:
                                transfer.latest_project_backup(project, configured)
                            self.assertEqual(search.call_args_list[0].args[0], expected)
                    deployment = luntu.Deployment(project, project / "config", "loaf")
                    self.assertEqual(deployment.variables()["LOAF_BACKUP_DIR"], str(data / "exports"))
                # Every generated file goes to the data folder, which the first writer creates.
                for project, data, dist in ((checkout, checkout / "data", ""), (portable, portable / "data", ""),
                                            (system, system, "dist/")):
                    self.assertEqual(assets.data_path(project, Path("dist/logs/a.log")), data / f"{dist}logs/a.log")
                    self.assertEqual(transfer.import_note(project, "loaf"), data / ".loaf-import-loaf.json")
                    with locks.project_lock(project):
                        self.assertTrue((data / ".run.lock").is_file())
                self.assertFalse((checkout / "exports").exists())

    @unittest.skipIf(os.name == "nt", "POSIX modes")
    def test_the_data_folder_of_a_shared_project_belongs_to_its_group(self):
        with tempfile.TemporaryDirectory() as name:
            shared, private = Path(name, "shared"), Path(name, "private")
            for folder, mode in ((shared, 0o2770), (private, 0o755)):
                folder.mkdir()
                folder.chmod(mode)
            self.assertEqual(assets.prepare_storage(shared).stat().st_mode & 0o7777, 0o2770)
            self.assertFalse(assets.prepare_storage(private).stat().st_mode & 0o2000)
            with self.assertRaises(FileNotFoundError):
                assets.prepare_storage(Path(name, "missing"))
            self.assertFalse(Path(name, "missing").exists())


class SettingsFolderTests(unittest.TestCase):
    """loaf writes no lock, log or other generated file below a settings folder (CFG-9)."""

    def test_a_command_in_or_on_a_settings_folder_is_refused_before_it_writes(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name).resolve()
            project, system = root / "project", root / "etc"
            for folder in (project / "config/models", system / "sub", root / "own"):
                folder.mkdir(parents=True)
            for folder in (project / "config", root / "own"):
                (folder / "luntu.ini").touch()
            before = sorted(root.rglob("*"))
            cases = ((project / "config", ()), (project / "config/models", ()), (system / "sub", ()), (root / "own", ()),
                     (root, ("--project-dir", str(project / "config"))),
                     (root, ("--project-dir", str(project), "--config-dir", str(project))))
            for folder, options in cases:
                with self.subTest(folder=folder, options=options), mock.patch.object(Path, "cwd", return_value=folder), \
                        mock.patch.object(assets, "system_directories", return_value=(system, root / "var")), \
                        mock.patch.object(assets, "debian_package", return_value=False), \
                        mock.patch.object(cli, "active_virtualenv", return_value=False), \
                        mock.patch.object(cli.subprocess, "run") as run, \
                        redirect_stderr(io.StringIO()) as errors:
                    with self.assertRaises(SystemExit) as stopped:
                        cli.main(["docker", "rm", "containers", *options])
                    self.assertEqual(stopped.exception.code, 2)
                    self.assertIn("settings folder", errors.getvalue())
                    self.assertIn("--project-dir", errors.getvalue())
                    run.assert_not_called()
            self.assertEqual(sorted(root.rglob("*")), before)
            with mock.patch.object(assets, "system_directories", return_value=(system, root / "var")):
                self.assertIsNone(cli.settings_folder_problem(project, project / "config"))
                self.assertIsNone(cli.settings_folder_problem(root / "new", system))


class SettingsDatabaseRestoreTests(unittest.TestCase):
    def test_restoring_luntu_accounts_updates_the_live_database_and_keeps_secrets_and_hashes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings" / "loaf.db"
            path.parent.mkdir()
            db = store.Store(str(path))
            self.addCleanup(db.close)
            db.set_secrets({"luntu-guard-key": "guard-secret", "terminal-key": "terminal-secret"})
            alice = db.add_account("alice", accounts.hash_password("alice-pass-123", n=1024), ["r.view", "s.view"])
            bob = db.add_account("bob", accounts.hash_password("bob-pass-123", n=1024), ["r.view"])
            path.with_name("accounts.json").write_text(json.dumps([
                {"id": alice["id"], "name": "anna", "permissions": ["s.view", "s.services"]},
                {"id": "carol", "name": "carol", "permissions": ["r.view", "r.run"]},
            ]), encoding="utf-8")
            with mock.patch.dict(os.environ, {store.ENVIRONMENT: str(path)}):
                luntu.restore_accounts(Path(folder), "loaf")
                luntu.save_settings(Path(folder), "loaf", {"openwebui.port": "3210"})

            people = {row["name"]: row for row in db.accounts()}
            self.assertEqual(set(people), {"anna", "carol"})
            self.assertEqual(people["anna"]["id"], alice["id"])
            self.assertEqual(people["anna"]["permissions"], ["s.services", "s.view"])
            self.assertFalse(people["anna"]["blocked"])
            self.assertTrue(accounts.verify_password("alice-pass-123", db.sign_in("anna")[1]))
            self.assertTrue(people["carol"]["blocked"])
            self.assertEqual(db.sign_in("carol")[1], accounts.NO_ACCOUNT)
            self.assertIn(bob["id"], json.loads(db.facts()["retired_accounts"]))
            self.assertEqual(db.secrets(), {"luntu-guard-key": "guard-secret", "terminal-key": "terminal-secret"})
            self.assertEqual(db.settings()["openwebui.port"], "3210")

    # Issue 31: the restore says which administrator it kept.
    def test_restoring_administrators_without_passwords_keeps_the_current_one_and_says_so(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings" / "loaf.db"
            path.parent.mkdir()
            db = store.Store(str(path))
            self.addCleanup(db.close)
            db.add_account("admin", accounts.hash_password("admin-pass-123", n=1024), list(accounts.ALL))
            older = [permission for permission in accounts.ALL if permission != "r.all.write"]
            path.with_name("accounts.json").write_text(json.dumps([
                {"id": "chief", "name": "admin", "permissions": older}]), encoding="utf-8")
            output = io.StringIO()
            with mock.patch.dict(os.environ, {store.ENVIRONMENT: str(path)}), redirect_stdout(output):
                luntu.restore_accounts(Path(folder), "loaf", "max (host)")
            self.assertIn("Kept the administrator admin.kept with its password", output.getvalue())
            self.assertIn("loaf research ui-account NAME", output.getvalue())
            # The archived permissions stay as they are: nothing is added to an older export.
            self.assertEqual(db.account("chief")["permissions"], sorted(older))
            self.assertTrue(accounts.verify_password("admin-pass-123", db.sign_in("admin.kept")[1]))

    def test_restoring_an_empty_or_invalid_account_list_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings" / "loaf.db"
            path.parent.mkdir()
            db = store.Store(str(path))
            self.addCleanup(db.close)
            db.add_account("admin", accounts.hash_password("admin-pass-123", n=1024), list(accounts.ALL))
            with mock.patch.dict(os.environ, {store.ENVIRONMENT: str(path)}):
                for content in ("[]", "not json", json.dumps([{"id": "../x", "name": "x", "permissions": []}])):
                    path.with_name("accounts.json").write_text(content, encoding="utf-8")
                    with self.assertRaises(luntu.LuntuError):
                        luntu.restore_accounts(Path(folder), "loaf")


class LauncherContextTests(unittest.TestCase):
    def test_the_luntu_image_context_carries_the_standalone_launcher(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder) / "project"
            project.mkdir()
            package = Path(folder) / "package"
            (package / "data").mkdir(parents=True)
            (package / "data" / "marker").write_text("x", encoding="utf-8")
            launcher = project / "data" / "dist" / "loaf"
            launcher.parent.mkdir(parents=True)
            payload = transfer.EXECUTABLE_HEADER + transfer.PAYLOAD_MARKER + b"fixture"
            launcher.write_bytes(payload)
            launcher.chmod(0o755)
            with mock.patch.object(assets, "DATA_DIR", package / "data"), \
                    mock.patch.object(assets, "release_version", return_value="9.9.9"), \
                    mock.patch.object(transfer, "release_executable", return_value=launcher):
                context = luntu.package_context(project)
            copied = context / "data" / "standalone" / "loaf"
            self.assertEqual(copied.read_bytes(), payload)
            self.assertTrue(transfer.standalone_executable(copied))
            self.assertTrue(os.access(copied, os.X_OK))
            self.assertEqual((context / "data" / "version").read_text(encoding="utf-8").strip(), "9.9.9")

    def test_release_version_reads_the_image_version_file_when_metadata_is_absent(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(assets, "source_checkout", return_value=None), \
                mock.patch.object(assets, "DATA_DIR", Path(folder)), \
                mock.patch.object(assets.importlib.metadata, "version",
                                  side_effect=assets.importlib.metadata.PackageNotFoundError("loaf")):
            (Path(folder) / "version").write_text("0.12.0+build.29\n", encoding="utf-8")
            self.assertEqual(assets.release_version(), "0.12.0+build.29")
            (Path(folder) / "version").unlink()
            self.assertEqual(assets.release_version(), "unknown")


@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the guard tests.")
class GuardBackupTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="loaf-guard-backups-")
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name) / "project"
        self.project.mkdir()
        (self.project / "config").mkdir()
        (self.project / "config/luntu.ini").write_text("[transfer]\nbackup_dir = exports\n", encoding="utf-8")
        self.store = store.Store(str(Path(self.temp.name) / "loaf.db"))
        self.addCleanup(self.store.close)
        keys = Path(self.temp.name) / "keys"
        keys.mkdir()
        for name, value in {guard.GATE_KEY: "gate-secret", guard.GUARD_KEY: "guard-secret",
                            guard.ACTOR_KEY: "actor-secret"}.items():
            (keys / name).write_text(value, encoding="utf-8")
        for name, permissions in {"admin": list(accounts.ALL), "viewer": ["s.view", "r.all"],
                                  "operator": ["s.view", "s.services"], "nobody": []}.items():
            self.store.add_account(name, accounts.hash_password(f"{name}-pass-123", n=1024), permissions)
        self.runtime = commands.Runtime(["--project-dir", str(self.project), "--namespace="], self.store, CommandEngine())
        self.guard = guard.Guard(self.runtime, keys)
        self.dir = backups.backup_dir(self.runtime.scope())
        self.dir.mkdir(parents=True)
        write_backup(self.dir)
        self.client = TestClient(TestServer(guard.make_app(self.guard)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    def headers(self, account=None, key="guard-secret"):
        headers = {"Authorization": f"Bearer {key}"}
        if account:
            found = self.store.account(account)
            headers["X-Loaf-Account"] = account
            headers[actor.ACTOR_HEADER] = actor.issue(
                b"actor-secret", account, found["permissions"] if found is not None else [])
        return headers

    async def call(self, method, path, *, account="admin", key="guard-secret", body=None):
        return await self.client.request(method, path, headers=self.headers(account, key), json=body)

    async def test_the_view_needs_s_view_and_lists_the_folders_and_the_tree(self):
        answer = await self.call("GET", "/system/backups")
        self.assertEqual(answer.status, 200)
        data = await answer.json()
        self.assertEqual(set(data), {"dir", "writable", "launcher", "parts", "backups", "running"})
        self.assertEqual([entry["name"] for entry in data["backups"]], [NAME])
        self.assertEqual([group["id"] for group in data["parts"]], ["project", "images", "volumes"])
        self.assertIsNone(data["running"])
        self.assertEqual((await self.call("GET", "/system/backups", account="viewer")).status, 200)
        self.assertEqual((await self.call("GET", "/system/backups", account="nobody")).status, 403)
        self.assertEqual((await self.call("GET", "/system/backups", key="wrong")).status, 401)

    async def test_the_host_file_route_stages_a_file_through_the_guard(self):
        sources = self.project / "data" / "datasets"
        sources.mkdir(parents=True)
        source = sources / "upload.jsonl"
        source.write_text('{"text": "hello"}\n', encoding="utf-8")
        # The guard does not mount Luntu's ledger folder: a helper container gets the content on standard input.
        def helper(command, **options):
            self.assertIn("loaf-luntu:/luntu", command)
            self.assertTrue(command[-1].startswith("/luntu/ledger/host-uploads/"))
            staged = Path(self.temp.name) / command[-1].removeprefix("/luntu/ledger/")
            staged.parent.mkdir(exist_ok=True)
            staged.write_bytes(options["stdin"].read())
            return subprocess.CompletedProcess(command, 0, "", "")

        with mock.patch.object(luntu, "own_image", return_value="sha256:own"), \
                mock.patch.object(luntu.subprocess, "run", side_effect=helper):
            answer = await self.call("POST", "/host/file", body={"path": str(source)})
        self.assertEqual(answer.status, 200)
        failed = subprocess.CompletedProcess([], 1, "", "no space left\n")
        with mock.patch.object(luntu, "own_image", return_value="sha256:own"), \
                mock.patch.object(luntu.subprocess, "run", return_value=failed):
            broken = await self.call("POST", "/host/file", body={"path": str(source)})
        self.assertEqual((broken.status, (await broken.json())["error"]), (400, "cannot read the host path: no space left"))
        data = await answer.json()
        self.assertEqual((data["name"], data["size"], data["source_path"]),
                         ("upload.jsonl", source.stat().st_size, str(source.resolve())))
        staged = Path(self.temp.name) / data["key"]
        self.assertEqual(staged.read_text(encoding="utf-8"), '{"text": "hello"}\n')
        denied = await self.call("POST", "/host/file", body={"path": str(source)}, account="viewer")
        self.assertEqual(denied.status, 403)
        self.assertIn("r.run", (await denied.json())["error"])
        self.assertEqual((await self.call("POST", "/host/file", body={"path": str(source)}, account="nobody")).status, 403)
        outside = self.project / "outside.jsonl"
        outside.write_text("not a dataset\n", encoding="utf-8")
        refused = await self.call("POST", "/host/file", body={"path": str(outside)})
        self.assertEqual(refused.status, 403)
        self.assertEqual((await refused.json())["error"], "path must be inside the dataset sources folder.")
        escaped = sources / "escape.jsonl"
        escaped.symlink_to(outside)
        self.assertEqual((await self.call("POST", "/host/file", body={"path": str(escaped)})).status, 403)
        self.assertEqual((await self.call("POST", "/host/file", body={"path": "relative"})).status, 400)
        self.assertEqual((await self.call("POST", "/host/file", body={"path": str(sources)})).status, 400)
        self.assertEqual((await self.call("POST", "/host/file", body={"path": str(sources / "missing")})).status, 404)
        self.assertEqual((await self.call("POST", "/host/file", body={})).status, 400)

    async def test_the_inspect_route_reads_backups_in_the_backup_folder_and_needs_s_view(self):
        folder = self.dir / NAME
        answer = await self.call("GET", f"/system/backups/inspect?path={folder}")
        self.assertEqual(answer.status, 200)
        data = await answer.json()
        self.assertEqual((data["kind"], data["name"], data["namespace"]), ("folder", folder.name, "loaf"))
        self.assertEqual([item["type"] for item in data["details"]["items"]], ["config", "luntu"])
        self.assertEqual((await self.call("GET", f"/system/backups/inspect?path={folder}", account="viewer")).status, 200)
        self.assertEqual((await self.call("GET", f"/system/backups/inspect?path={folder}", account="nobody")).status, 403)
        outside = Path(self.temp.name) / "outside"
        outside.mkdir()
        outside_folder = write_backup(outside)
        refused = await self.call("GET", f"/system/backups/inspect?path={outside_folder}")
        self.assertEqual(refused.status, 403)
        self.assertEqual((await refused.json())["error"], "path must be inside the backup folder.")
        self.assertEqual((await self.call("GET", f"/system/backups/inspect?path={outside_folder}",
                                          account="viewer")).status, 403)
        for path, expected in (("relative", 400), (str(self.dir / "missing"), 404)):
            answer = await self.call("GET", f"/system/backups/inspect?path={path}")
            self.assertEqual(answer.status, expected, path)
        self.assertEqual((await self.call("GET", "/system/backups/inspect")).status, 400)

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
            self.assertIn("Another export command", (await answer.json())["error"])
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
                         ("Export and restore", "Restoring replaces data", "s.view"))
        sensitive = dict(accounts.GROUPS)["Sensitive"]
        self.assertIn(permission, sensitive)
        self.assertIn("x.backups", dict((name, members) for name, members, _ in accounts.ROLES)["Administrator"])
        self.assertFalse(any("x.backups" in members for name, members, _ in accounts.ROLES if name != "Administrator"))


if __name__ == "__main__":
    unittest.main()
