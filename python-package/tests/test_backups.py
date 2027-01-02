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
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest import mock

from loaf import accounts, actor, assets, backups, cli, commands, config, locks, luntu, snapshots, store, system, transfer
from loaf.testgroups import optional
from tests.test_commands import FakeEngine as CommandEngine, Recorder

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None
if HAS_AIOHTTP:
    from aiohttp.test_utils import TestClient, TestServer
    from loaf import guard

NAME = "20261220-1015_local-ai-ferry"
SHA = "0" * 64
# The parts of Luntu's volume that an import of the accounts and projects replaces.
PARTS = ("ledger", "settings/accounts.json")


def manifest(types=("config", "accounts"), **changes):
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


GROUP_IDS = ["docker-images", "setup-files", "model-store", "datasets", "luntu-data", "webui", "research", "traces"]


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
        write_backup(self.dir, data=manifest(("config", "images", "accounts", "chats", "terminals")))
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
        tree = {group["id"]: [leaf["id"] for leaf in group["children"] if leaf["available"]] for group in entry["parts"]}
        self.assertEqual(tree, {"docker-images": ["images"], "setup-files": [], "model-store": [], "datasets": [], "luntu-data": ["config", "accounts"],
                                "webui": ["chats", "terminals"], "research": [], "traces": []})
        leaves = backups.leaves(entry["parts"])
        # Every part is there: one that the export lacks says so and cannot be chosen.
        self.assertEqual(sorted(leaves), sorted(transfer.TYPES))
        self.assertTrue(all(leaf["default"] == leaf["available"] for leaf in leaves.values()))
        self.assertEqual((leaves["models"]["reason"], leaves["models"]["size"]), ("Not in this export", None))
        self.assertEqual(leaves["terminals"]["requires"], ["chats"])
        self.assertEqual(leaves["accounts"]["size"], 100)
        self.assertIn("loaf/ollama-offline:latest", leaves["images"]["note"])
        details = entry["details"]
        self.assertEqual((details["loaf"], details["client"], details["version"], details["archive"],
                          details["files"], details["bytes"]),
                         ("0.0.0", None, transfer.ARCHIVE_VERSION, f"{NAME}.tar.gz", 5, 500))
        self.assertEqual([item["type"] for item in details["items"]],
                         ["config", "images", "accounts", "chats", "terminals"])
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
    # The guard writes UTC and the command line local time: the newest export is first whoever made it.
    def test_the_creation_time_is_compared_in_one_time_zone(self):
        older, newer = (backups._created({"created": text}, Path("unused"))
                        for text in ("2026-12-27T21:48:22+01:00", "2026-12-27T20:53:38+00:00"))
        self.assertEqual(older, "2026-12-27T20:48:22+00:00")
        self.assertLess(older, newer)

    def test_inspect_folder_reports_parts_size_created_launcher_and_details(self):
        folder = write_backup(self.dir, data=manifest(("config", "images", "accounts", "chats", "terminals")))
        info = backups.inspect_path(folder, 5)
        self.assertEqual((info["kind"], info["name"], info["error"]), ("folder", NAME, None))
        self.assertEqual(info["path"], str(folder))
        self.assertEqual(info["created"], "2026-12-20T10:15:00+00:00")
        self.assertIn("T", info["modified"])
        self.assertIn("T", info["archive_mtime"])
        self.assertGreater(info["size"], 0)
        self.assertEqual((info["namespace"], info["launcher"]), ("loaf", True))
        self.assertEqual([group["id"] for group in info["parts"]], GROUP_IDS)
        self.assertEqual([item["type"] for item in info["details"]["items"]],
                         ["config", "images", "accounts", "chats", "terminals"])
        self.assertEqual(info["details"]["archive"], f"{NAME}.tar.gz")

    def test_inspect_archive_file_reports_the_same_parts_and_its_own_size(self):
        folder = write_backup(self.dir, data=manifest(("config", "accounts")))
        archive = sorted(folder.glob("*.tar.gz"))[0]
        info = backups.inspect_path(archive, 5)
        self.assertEqual((info["kind"], info["name"], info["path"]), ("archive", archive.name, str(archive)))
        self.assertEqual(info["size"], archive.stat().st_size)
        self.assertEqual(info["created"], "2026-12-20T10:15:00+00:00")
        self.assertFalse(info["launcher"])
        self.assertEqual([item["type"] for item in info["details"]["items"]], ["config", "accounts"])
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

    # A passed check is remembered beside the folders and holds only for the archive that was checked.
    def test_a_verified_export_is_marked_until_its_archive_changes(self):
        folder = write_backup(self.dir)
        archive = backups.archive_of(folder, 5)
        shown = lambda: backups.entry(folder, 5)["verified"]
        self.assertIsNone(shown())
        with mock.patch.object(transfer, "verify_backup") as check:
            backups.verify(archive, "loaf")
            self.assertRegex(shown(), r"^20\d\d-.*\+00:00$")
            self.assertEqual(backups.inspect_path(folder, 5)["verified"], shown())
            self.assertIn(shown(), backups.report_inspection(backups.inspect_path(folder, 5)))
            self.assertEqual(sorted(path.name for path in folder.iterdir()), sorted((f"{NAME}.tar.gz", transfer.LAUNCHER)))
            # A failed check takes the mark away.
            check.side_effect = transfer.TransferError("damaged")
            with self.assertRaises(transfer.TransferError):
                backups.verify(archive, "loaf")
            self.assertIsNone(shown())
            check.side_effect = None
            backups.verify(archive, "loaf")
            os.utime(archive.path, ns=(1, 1))
            self.assertIsNone(shown())
            # A folder without write access loses only the mark, not the check.
            with mock.patch.object(Path, "write_text", side_effect=PermissionError):
                backups.verify(archive, "loaf")
        (self.dir / backups.VERIFIED).write_text("[broken", encoding="utf-8")
        self.assertIsNone(shown())
        self.assertEqual([item["name"] for item in backups.scan(self.dir, 5)], [NAME])

    def test_report_inspection_prints_parts_sizes_dates_and_launcher(self):
        folder = write_backup(self.dir)
        text = backups.report_inspection(backups.inspect_path(folder, 5))
        for expected in ("Export inspection", str(folder), "export folder", "Created", "2026-12-20T10:15:00+00:00",
                         "Archive size", "Deployment", "Loaf version", "Launcher", "present", "Parts", "Settings",
                         "Accounts", "Total"):
            self.assertIn(expected, text)


class TreeTests(BackupFixture):
    def test_the_tree_of_a_new_backup_follows_the_defaults_of_the_deployment(self):
        tree = backups.create_parts(self.scope)
        self.assertEqual([group["id"] for group in tree], GROUP_IDS)
        self.assertEqual([group["origin"] for group in tree], ["fetched"] * 4 + ["local"] * 4)
        leaves = backups.leaves(tree)
        images = [f"image:{name}" for name in config.TRANSFER_IMAGES]
        self.assertEqual([leaf["id"] for leaf in tree[0]["children"]], images)
        self.assertEqual([leaf["id"] for leaf in tree[1]["children"]], ["installers", "source"])
        self.assertEqual(sorted(leaves), sorted([*images, *(kind for kind in transfer.TYPES if kind != "images")]))
        # BAK-5: the packaged defaults take every part that the deployment has.
        self.assertTrue(leaves["models"]["default"] and leaves["accounts"]["default"] and leaves["image:ollama"]["default"])
        for name, leaf in leaves.items():
            self.assertEqual(leaf["default"], leaf["available"] and name not in transfer.OPTIONAL_TYPES, name)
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
                 for index, kind in enumerate(("models", "models-research", "datasets-hub", "chats", "terminals",
                                               "tools", "models-training", "accounts"), start=1)}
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
        self.assertEqual(leaves["accounts"]["size"], 800)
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
        kinds, groups = backups.create_selection(self.scope, ["accounts", "config", "image:ollama", "image:open-webui"])
        self.assertEqual((kinds, groups), (("config", "images", "accounts"), ("ollama", "open-webui")))
        self.assertEqual(backups.create_selection(self.scope, ["config", "config"])[0], ("config",))

    def test_every_part_serves_the_purposes_of_its_type(self):
        leaves = backups.leaves(backups.create_parts(self.scope))
        for name, leaf in leaves.items():
            if name in transfer.OPTIONAL_TYPES:
                self.assertEqual(leaf["purposes"], [], name)
                continue
            # Every other part is either fetched again or made here.
            self.assertEqual(len(leaf["purposes"]), 2, name)
            self.assertIn("backup", leaf["purposes"], name)
        self.assertEqual(leaves["image:ollama"]["purposes"], ["transfer", "backup"])
        self.assertEqual(leaves["accounts"]["purposes"], ["local", "backup"])

    def test_a_restore_says_what_it_does_with_each_part(self):
        data = manifest(("config", "models", "accounts", "images"), deployment="other")
        leaves = backups.leaves(backups.restore_parts(data))
        self.assertEqual({name: leaf["effect"] for name, leaf in leaves.items() if leaf["available"]},
                         {"images": "replaces", "models": "adds its models, keeps the others", "config": "replaces",
                          "accounts": "merged"})
        self.assertEqual([name for name, leaf in leaves.items() if leaf["available"] and not leaf["replaces"]], ["models", "accounts"])
        self.assertEqual([name for name, leaf in leaves.items() if leaf["available"] and leaf["stops"]], ["models", "accounts"])
        # Into another deployment only the types without a deployment go.
        leaves = backups.leaves(backups.restore_parts(data, "loaf"))
        self.assertEqual([name for name, leaf in leaves.items() if leaf["available"]], ["models"])
        self.assertIn("deployment that exported it", leaves["accounts"]["reason"])
        self.assertEqual(leaves["chats"]["reason"], "Not in this export")

    # The guard sees the code of the project read-only (RUI-10).
    def test_only_the_host_restores_the_source_checkout(self):
        data = manifest(("config", "source"))
        self.assertTrue(backups.leaves(backups.restore_parts(data))["source"]["available"])
        with mock.patch.dict(os.environ, {"LOAF_STORE": "/luntu/settings/loaf.db"}):
            leaf = backups.leaves(backups.restore_parts(data))["source"]
            self.assertEqual((leaf["available"], leaf["reason"]), (False, "Restore it on the host: loaf import source"))
            with self.assertRaisesRegex(backups.BackupError, "loaf import source"):
                backups.restore_selection(data, ["config", "source"])

    def test_an_entered_password_is_for_one_export_and_a_limited_time(self):
        now = [0.0]
        entered = backups.EnteredPasswords(clock=lambda: now[0])
        first, second = entered.keep("one"), entered.keep("two")
        self.assertTrue(entered.holds(first))
        self.assertEqual((entered.take(first), entered.take(first)), ("one", None))
        for reference in (None, 3, "", "unknown", first):
            self.assertFalse(entered.holds(reference))
            self.assertIsNone(entered.take(reference))
        now[0] = entered.SECONDS + 1
        self.assertFalse(entered.holds(second))
        references = [entered.keep(str(number)) for number in range(entered.LIMIT + 2)]
        self.assertEqual([entered.holds(reference) for reference in references], [False] * 2 + [True] * entered.LIMIT)

    def test_restoring_offers_only_what_the_archive_holds(self):
        data = manifest(("config", "chats", "terminals", "images"))
        self.assertEqual(backups.restore_selection(data, ["terminals", "config"]), ("config", "chats", "terminals"))
        self.assertEqual(backups.restore_selection(data, ["images"]), ("images",))
        for parts in (["accounts"], ["image:ollama"], [], None):
            with self.assertRaises(backups.BackupError, msg=str(parts)):
                backups.restore_selection(data, parts)

    def test_the_plan_of_a_transfer_follows_its_types(self):
        self.assertFalse(backups.stops_services(["config", "accounts"], restore=False))
        self.assertTrue(backups.stops_services(["chats"], restore=False))
        self.assertFalse(backups.stops_services(["models"], restore=False))
        self.assertTrue(backups.stops_services(["models"], restore=True))
        self.assertTrue(backups.stops_services(["accounts"], restore=True))
        self.assertFalse(backups.stops_services(["config", "images"], restore=True))
        # What is asked before a restore promises only what happens to these types.
        self.assertIn("Chats is moved aside", backups.replacement_text(["chats"]))
        for kinds in (["config"], ["images"], ["source", "models"]):
            text = backups.replacement_text(kinds)
            self.assertNotIn("moved aside", text)
            self.assertIn("not put back", text)
        self.assertEqual(backups.replacement_text(["models"]), "What this deployment lacks of Chat models is added; the rest stays.")
        text = backups.replacement_text(["accounts", "config"])
        self.assertTrue("moved aside" not in text and "not put back" in text
                        and text.endswith("The passwords and administrators of this deployment stay; the other accounts are merged."))
        self.assertIn("Projects and run history is moved aside", backups.replacement_text(["accounts", "projects"]))
        self.assertTrue(backups.pauses_luntu(["accounts"]))
        self.assertFalse(backups.pauses_luntu(["models-research"]) or backups.pauses_luntu(["accounts"], restore=False))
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

    def test_an_export_of_another_user_stays_visible_when_it_cannot_be_deleted(self):
        folder = write_backup(self.dir)
        with mock.patch.object(backups.os, "access", return_value=False), \
                self.assertRaisesRegex(backups.BackupError, f"loaf export --remove --archive {NAME}"):
            backups.delete_folder(self.scope, NAME)
        self.assertEqual([path.name for path in self.dir.iterdir()], [folder.name])


class CommandTests(BackupFixture):
    def setUp(self):
        super().setUp()
        self.store = store.Store(str(Path(self.temp.name) / "loaf.db"))
        self.addCleanup(self.store.close)
        self.engine = CommandEngine()
        self.runtime = commands.Runtime(self.arguments, self.store, self.engine)
        self.view = system.View(self.scope, self.store, self.engine)

    def test_creating_validates_the_parts_and_previews_the_plan(self):
        body = {"type": "backup.create", "parts": ["accounts", "config", "image:ollama"]}
        normalized = commands.normalize("backup.create", body, self.view)
        self.assertEqual(normalized, {"parts": ["config", "accounts", "image:ollama"], "encryption": "plain"})
        with mock.patch("loaf.transfer.release_executable", side_effect=transfer.TransferError("none")):
            preview = commands.preview_result("backup.create", normalized, self.view)
        self.assertEqual(preview["title"], "Create this export?")
        self.assertEqual(preview["verb"], "Export")
        self.assertFalse(preview["danger"])
        self.assertEqual(preview["lists"], [
            {"title": "Made here", "items": [{"label": "Luntu", "note": "Settings, Accounts"}]},
            {"title": "Downloaded or built", "items": [{"label": "Docker images", "note": "Ollama"}]}])
        self.assertEqual({fact["label"]: fact["value"] for fact in preview["facts"]}, {
            "Saved in": f"a new folder of {self.dir}", "Password": "None: whoever has the folder can read it",
            "Services": "Keep running", "Launcher": "Not included, so the other host needs loaf installed"})
        self.assertNotIn("warning", preview)
        # Passwords only leave encrypted, and only by an account that manages accounts.
        secrets = {**body, "parts": ["secrets"]}
        manager = {**secrets, "_permissions": ["x.users"]}
        self.assertEqual(commands.normalize("backup.create", manager, self.view),
                         {"parts": ["accounts", "secrets"], "encryption": "saved-password", "_permissions": ["x.users"]})
        for refused, message in ((secrets, "manages accounts"), ({**manager, "encryption": "plain"}, "only in an encrypted export")):
            with self.assertRaisesRegex(commands.CommandError, message):
                commands.normalize("backup.create", refused, self.view)
        for parts in ([], ["nope"], ["source"], None, "config"):
            with self.assertRaises(commands.CommandError, msg=str(parts)):
                commands.normalize("backup.create", {"parts": parts}, self.view)
        with mock.patch("os.access", return_value=False), self.assertRaises(commands.CommandError) as refused:
            commands.normalize("backup.create", body, self.view)
        for text in (str(self.dir), "--backup-dir", "[transfer] backup_dir"):
            self.assertIn(text, str(refused.exception))

    def test_an_export_is_encrypted_with_the_saved_or_an_entered_password(self):
        settings = replace(self.scope.settings, encrypt_exports=True)
        view = system.View(self.scope, self.store, self.engine)
        view.scope = replace(self.scope, settings=settings)
        # The setting decides only when the request does not.
        self.assertEqual(commands.normalize("backup.create", {"parts": ["config"]}, view)["encryption"], "saved-password")
        self.assertEqual(commands.normalize("backup.create", {"parts": ["config"], "encryption": "plain"}, view)["encryption"], "plain")
        for change in ({"encryption": "nope"}, {"encryption": None}, {"encryption": "entered-password"},
                       {"encryption": "entered-password", "_entered": "unknown"}):
            with self.assertRaises(commands.CommandError, msg=str(change)):
                commands.normalize("backup.create", {"parts": ["config"], **change}, view)
        reference = backups.ENTERED.keep("Entered-Password-1")
        body = commands.normalize("backup.create", {"parts": ["config"], "encryption": "entered-password",
                                                    "_entered": reference}, view)
        # Neither the password nor its reference is in what Activity shows, and the guard checks the stored body again.
        self.assertEqual(commands.command_text("backup.create", body), "backup.create entered-password")
        self.assertEqual(commands.normalize("backup.create", body, view), body)
        self.assertIn("loaf does not keep the password", commands.preview_result("backup.create", body, view)["warning"])
        given = []

        def export(args, scope, *, password, **options):
            given.append((args.encrypt, password))
            return 0

        with mock.patch.object(cli, "export_command", side_effect=export):
            commands.run("backup.create", body, self.runtime, Recorder())
            commands.run("backup.create", {"parts": ["config"], "encryption": "saved-password"}, self.runtime, Recorder())
            commands.run("backup.create", {"parts": ["config"], "encryption": "plain"}, self.runtime, Recorder())
            with self.assertRaisesRegex(commands.CommandError, "Enter it again"):
                commands.run("backup.create", body, self.runtime, Recorder())
        self.assertEqual(given, [(True, "Entered-Password-1"), (True, None), (False, None)])

    def test_the_preview_names_the_services_that_stop(self):
        self.engine.containers_data = [{"Labels": {"com.docker.compose.project": "loaf",
                                                   "com.docker.compose.service": "open-webui"},
                                        "State": "running", "Status": "Up 1 minute"}]
        preview = commands.build_preview("backup.create", {"parts": ["chats"]}, system.View(
            self.scope, self.store, self.engine))
        self.assertIn({"label": "Services", "value": "Open WebUI: stopped meanwhile, started again afterwards"}, preview["facts"])
        self.assertEqual(preview["docker"][0], "docker compose stop open-webui-online")
        # BAK-6: chat continues during an export of the models.
        preview = commands.build_preview("backup.create", {"parts": ["models"]}, system.View(self.scope, self.store, self.engine))
        self.assertIn({"label": "Services", "value": "Keep running"}, preview["facts"])
        leaves = backups.leaves(backups.create_parts(self.scope))
        self.assertEqual([name for name, leaf in leaves.items() if leaf["stops"]], ["chats", "terminals", "tools", "telemetry"])

    def test_restoring_validates_the_folder_and_the_parts_against_the_archive(self):
        write_backup(self.dir, data=manifest(("config", "chats", "terminals", "accounts")))
        body = {"type": "backup.restore", "name": NAME, "parts": ["terminals"]}
        normalized = commands.normalize("backup.restore", body, self.view)
        self.assertEqual(normalized, {"name": NAME, "parts": ["chats", "terminals"]})
        preview = commands.preview_result("backup.restore", normalized, self.view)
        self.assertEqual(preview["title"], f"Restore {NAME}?")
        self.assertFalse(preview["danger"])
        self.assertEqual(preview["lists"], [{
            "title": "Replaces your current data", "note": "It comes back if the restore fails.",
            "items": [{"label": "Chats", "size": "100 B"}, {"label": "Terminal files", "size": "100 B"}]}])
        luntu_preview = commands.preview_result(
            "backup.restore", commands.normalize("backup.restore", {**body, "parts": ["accounts"], "_permissions": ["x.users"]},
                                                 self.view), self.view)
        self.assertEqual(luntu_preview["lists"][0]["items"], [{
            "label": "Accounts", "size": "100 B", "note": "The administrators and passwords of this deployment stay"}])
        self.assertIn("Luntu", [fact["label"] for fact in luntu_preview["facts"]])
        # Settings are replaced in place, so a later failure does not bring them back.
        config_preview = commands.preview_result("backup.restore", {"name": NAME, "parts": ["config"]}, self.view)
        self.assertEqual([(entry["title"], [item["label"] for item in entry["items"]]) for entry in config_preview["lists"]],
                         [("Replaces directly", ["Settings"])])
        # The accounts of an export can get their permissions back by a restore.
        with self.assertRaisesRegex(commands.CommandError, "manages accounts can restore accounts"):
            commands.normalize("backup.restore", {**body, "parts": ["accounts"], "_permissions": ["x.backups"]}, self.view)
        for change in ({"name": "../x"}, {"name": None}, {"name": "20250101-0000_local-ai-ferry"},
                       {"parts": ["models"]}, {"parts": []}, {"parts": ["image:ollama"]}):
            with self.assertRaises(commands.CommandError, msg=str(change)):
                commands.normalize("backup.restore", {**body, **change}, self.view)

    def test_a_backup_of_another_namespace_restores_only_portable_types(self):
        write_backup(self.dir, data=manifest(("config", "models", "chats"), deployment="other"))
        with self.assertRaises(commands.CommandError):
            commands.normalize("backup.restore", {"name": NAME, "parts": ["config"]}, self.view)
        normalized = commands.normalize("backup.restore", {"name": NAME, "parts": ["models"]}, self.view)
        self.assertEqual(normalized["parts"], ["models"])
        preview = commands.preview_result("backup.restore", normalized, self.view)
        self.assertEqual([(entry["title"], entry["note"]) for entry in preview["lists"]], [("Adds", "What you have stays.")])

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

        def export(args, scope, *, compose, selected, steps, mcpo_path, groups, on_progress=None, client=None, password=None):
            calls.append((args.backup_dir, selected, groups, self.runtime.pause.status()["restoring"],
                          transfer._paused_services, on_progress is not None, client))
            return 0

        with (mock.patch.object(cli, "export_command", side_effect=export),
              mock.patch.object(cli, "running_services", return_value={"ollama", "webui", "luntu"}),
              mock.patch.object(cli, "stop_command") as stop, mock.patch.object(cli, "start_command") as start):
            commands.run("backup.create", {"parts": ["chats", "accounts", "image:ollama"]}, self.runtime, Recorder())
        backup_dir, selected, groups, paused, tolerated, has_progress, client = calls[0]
        self.assertEqual((backup_dir, selected, groups), (self.dir, ("images", "chats", "accounts"), ("ollama",)))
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
                commands.run("backup.create", {"parts": ["chats", "accounts"]}, self.runtime, Recorder())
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
        write_backup(self.dir, data=manifest(("config", "accounts", "chats")))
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
            commands.run("backup.restore", {"name": NAME, "parts": ["accounts", "chats"]}, self.runtime, Recorder())
        self.assertEqual(seen, [(self.project, ("chats", "accounts"), True, True, True, True)])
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
        write_backup(self.dir, data=manifest(("config", "accounts")))

        def restore(project, archive, kinds, **options):
            with options["luntu_lock"]():
                raise transfer.TransferError("volume in use")

        with (mock.patch.object(transfer, "restore", side_effect=restore),
              mock.patch.object(cli, "running_services", return_value={"webui"}),
              mock.patch.object(cli, "stop_command"), mock.patch.object(cli, "start_command") as start):
            with self.assertRaises(transfer.TransferError):
                commands.run("backup.restore", {"name": NAME, "parts": ["accounts"]}, self.runtime, Recorder())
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


    # Issue 36: a restore of research data keeps Luntu from changing it, and a pause can run inside.
    def test_a_freeze_waits_for_the_changes_in_flight_and_shows_no_restore(self):
        now = [0.0]

        def sleep(seconds):
            now[0] += seconds
            state = pause.poll()
            if state["read_only"] and now[0] > 1:
                pause.acknowledge(read_only=True)
            if state["paused"]:
                pause.acknowledge(True)
            if not state["paused"]:
                pause.acknowledge(False)
            if not state["read_only"]:
                pause.acknowledge(read_only=False)

        pause = backups.Pause(clock=lambda: now[0], sleep=sleep)
        pause.poll()
        with pause.freeze():
            self.assertGreater(now[0], 1)
            self.assertEqual((pause.poll()["read_only"], pause.poll()["paused"], pause.status()["restoring"]), (True, False, False))
            with pause.hold("Restoring x"):
                self.assertEqual((pause.poll()["read_only"], pause.poll()["paused"]), (True, True))
            self.assertTrue(pause.poll()["read_only"])
        self.assertFalse(pause.poll()["read_only"])
        pause = backups.Pause(clock=lambda: now[0], sleep=lambda seconds: (now.__setitem__(0, now[0] + seconds), pause.poll()))
        pause.poll()
        with self.assertRaisesRegex(backups.BackupError, "still receiving or changing"):
            with pause.freeze(limit=3):
                self.fail("the restore started")
        self.assertFalse(pause.poll()["read_only"])


class LockTests(unittest.TestCase):
    """The padlocks of the Exports page: which saved export password opens which encrypted export (Issue 35)."""

    def test_only_new_exports_and_new_passwords_are_tried(self):
        opens = {"a": "new", "b": "old", "c": "elsewhere"}
        tried, reads = [], []
        saved = [{"name": "export-password", "value": "new"}, {"name": "export-password-20261201", "value": "old"}]

        def passwords(*_):
            reads.append(1)
            return list(saved)

        def fits(archive, password):
            tried.append((archive.name, password))
            return opens[archive.name] == password

        with tempfile.TemporaryDirectory() as temporary, \
                mock.patch.object(backups, "backup_dir", return_value=Path(temporary)), \
                mock.patch.object(backups, "folder_of", side_effect=lambda scope, name: Path(temporary) / name), \
                mock.patch.object(backups, "archive_of", side_effect=lambda folder, minimum: self.archive(folder.name)), \
                mock.patch.object(transfer, "fingerprint", side_effect=lambda archive: archive.name), \
                mock.patch.object(transfer, "fits", side_effect=fits), \
                mock.patch.object(luntu, "export_passwords", side_effect=passwords):
            for name in ("a", "b", "c", "plain"):
                (Path(temporary) / name).mkdir()
            locks = backups.Locks()

            def answer(days):
                marks, tries = locks.pending(mock.Mock(), days)
                for attempt in tries:
                    attempt()
                return locks.answer(marks)

            days = {"export-password": "2", "export-password-20261201": "1"}
            expected = {"a": "export-password", "b": "export-password-20261201", "c": None}
            self.assertEqual(answer(days), expected)
            # The second password is not tried on what the first one opened.
            self.assertEqual(tried, [("a", "new"), ("b", "new"), ("b", "old"), ("c", "new"), ("c", "old")])
            self.assertEqual((answer(days), len(tried), len(reads)), (expected, 5, 1))
            self.assertNotIn("new", repr(vars(locks)))
            # A removed password opens nothing any more, and a new one is tried only where none fits.
            saved[1:] = [{"name": "export-password-20261202", "value": "elsewhere"}]
            days = {"export-password": "2", "export-password-20261202": "1"}
            self.assertEqual(answer(days), {"a": "export-password", "b": None, "c": "export-password-20261202"})
            self.assertEqual(tried[5:], [("b", "elsewhere"), ("c", "elsewhere")])

    @staticmethod
    def archive(name):
        found = mock.Mock(encrypted=name != "plain")
        found.name = name
        return found


class TransferReplaceTests(unittest.TestCase):
    def test_a_service_container_of_luntu_does_not_block_a_paused_transfer(self):
        listing = b"luntu-ui\nluntu-guard\n"
        with mock.patch("subprocess.check_output", return_value=listing):
            with self.assertRaises(transfer.TransferError):
                transfer.require_inactive_volume(Path("."), "loaf-luntu")
            with transfer.paused_services(("luntu-ui", "luntu-guard")):
                transfer.require_inactive_volume(Path("."), "loaf-luntu")
            with transfer.paused_services(("luntu-ui",)), self.assertRaises(transfer.TransferError):
                transfer.require_inactive_volume(Path("."), "loaf-luntu")
        # A container that is not Compose's has no service label and always blocks.
        with mock.patch("subprocess.check_output", return_value=b"\n"), transfer.paused_services(("luntu-ui",)):
            with self.assertRaises(transfer.TransferError):
                transfer.require_inactive_volume(Path("."), "loaf-luntu")
        self.assertEqual(transfer._paused_services, frozenset())

    def test_replacing_stashes_only_the_luntu_folders_keeps_subpath_folders_and_merges_its_archive(self):
        with mock.patch("subprocess.run") as run:
            transfer.stash_volume(Path("."), "loaf", "loaf-luntu", "stash", PARTS)
            transfer.stash_volume(Path("."), "loaf", "loaf-chats", "stash")
            transfer.stash_volume(Path("."), "loaf", "loaf-models-training", "stash")
            transfer.rollback_volume(Path("."), "loaf", "loaf-chats", "stash")
            transfer.commit_volume(Path("."), "loaf", "loaf-chats", "stash")
        luntu_call, chats_call, training_call, rollback_call, commit_call = (
            call.args[0] for call in run.call_args_list)
        self.assertIn(transfer.STASH_VOLUME, luntu_call)
        self.assertEqual(luntu_call[-4:], ["stash", "paths", *PARTS])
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
            subprocess.run(["/bin/sh", "-c", script, "x", stash, "paths", *PARTS], check=True)
            self.assertEqual(list((root / "ledger").iterdir()), [])
            self.assertEqual((root / "ledger").stat().st_ino, inode)
            self.assertEqual(sorted(path.name for path in (root / "settings").iterdir()), ["loaf.db"])
            (root / "ledger" / "new").write_text("new")
            (root / "settings" / "accounts.json").write_text('["new"]')
            subprocess.run(["/bin/sh", "-c", rollback, "x", stash, "paths", *PARTS], check=True)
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
        archive = mock.Mock(items={"accounts": {"members": [{"path": transfer.LUNTU_ACCOUNTS}]}},
                            skip_terminal_server=False, skip_mcpo=False, skip_web_search=False,
                            location="bundle")
        targets = transfer.ImportTargets("loaf-chats", "loaf-terminals", None,
                                         {"accounts": {"loaf-luntu": "data"}}, [],
                                         "loaf-tools", False, False, False, [], ["loaf-luntu"],
                                         parts={"loaf-luntu": ["settings/accounts.json"]})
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
                mock.patch.object(transfer, "requested_types", return_value=("accounts",)),
                mock.patch.object(transfer, "import_targets", return_value=targets),
                mock.patch.object(transfer, "unpack", return_value=({}, "0" * 64)),
                mock.patch.object(transfer, "check_mcpo_members", return_value=set()),
                mock.patch.object(luntu, "has_store", return_value=False),
                mock.patch.object(transfer, "holds_accounts", return_value=True),
                mock.patch.object(transfer, "ensure_compose_volume"),
                mock.patch.object(transfer, "_stashes", return_value=[]),
                mock.patch.object(transfer, "stash_volume", side_effect=stash),
                mock.patch.object(transfer, "rollback_volume", side_effect=rollback),
                mock.patch.object(transfer, "commit_volume"),
                mock.patch.object(transfer, "docker_archive", side_effect=transfer.TransferError("disk full")),
            ):
                stack.enter_context(patcher)
            with self.assertRaises(transfer.TransferError):
                transfer.restore(Path(folder), archive, ("accounts",), namespace="loaf", replace=True,
                                 luntu_lock=lock, database_lock=ExitStack())
        self.assertEqual(events, ["enter", ("stash", "loaf-luntu", ("settings/accounts.json",)),
                                  ("rollback", "loaf-luntu", ("settings/accounts.json",)), "exit"])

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
                    variables = deployment.variables()
                    self.assertEqual(variables["LOAF_BACKUP_DIR"], str(data / "exports"))
                    # What the guard writes exists before its start, and none of it holds the project or its code.
                    writable = [Path(path) for name, path in variables.items()
                                if name.startswith("LOAF_GUARD_") and name.endswith("_DIR") or name == "LOAF_CONFIG_DIR"]
                    self.assertEqual(len(writable), 6)
                    for path in (*writable, data / "exports"):
                        self.assertTrue(path.is_dir(), path)
                        for code in (project, data, project / "python-package", data / ".venv", data / "dist"):
                            self.assertFalse(code.is_relative_to(path), path)
                # Every generated file goes to the data folder, which the first writer creates.
                for project, data, dist in ((checkout, checkout / "data", ""), (portable, portable / "data", ""),
                                            (system, system, "dist/")):
                    self.assertEqual(assets.data_path(project, Path("dist/logs/a.log")), data / f"{dist}logs/a.log")
                    self.assertEqual(transfer.import_note(project, "loaf"), data / "state/.loaf-import-loaf.json")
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


class ImportStopTests(unittest.TestCase):
    def test_an_import_stops_the_services_to_replace_or_to_add_to_what_luntu_keeps_open(self):
        for kinds, replace, expected in (
                (("models-research",), False, True), (("accounts",), False, True), (("chats",), False, False),
                (("chats",), True, True), (("config", "images"), True, False), (("models",), False, False)):
            with self.subTest(kinds=kinds, replace=replace):
                self.assertEqual(backups.import_stops(kinds, replace=replace), expected)


class AddedDataTests(unittest.TestCase):
    """What an import adds to a volume with data: every entry as a whole, and nothing that is there changes."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "volume"
        self.write(self.root, {"hub/kept/model": "mine", "hub/partial/part": "p", "own/file": "o"})
        source = Path(folder.name) / "source"
        self.write(source, {"data/hub/kept/model": "theirs", "data/hub/kept/extra": "x", "data/hub/new/model": "n",
                            "data/top/model": "t", "data/own/file": "theirs"})
        self.archive = Path(folder.name) / "data.tar"
        subprocess.run(["tar", "-cf", str(self.archive), "-C", str(source), "data"], check=True)
        self.before = self.files()

    @staticmethod
    def write(root, files):
        for name, text in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)

    def files(self):
        return {path.relative_to(self.root).as_posix(): path.read_text() for path in self.root.rglob("*") if path.is_file()}

    def run_script(self, script, archive=None):
        for place in ("cd /volume", "cd /transfer/data"):
            script = script.replace(place, f"cd {self.root}")
        with open(archive or os.devnull, "rb") as stream:
            return subprocess.run(["/bin/sh", "-c", script, "x", ".loaf-restore-a"], stdin=stream, capture_output=True)

    def test_only_what_is_missing_takes_its_place_and_only_after_the_mark(self):
        self.assertEqual(self.run_script(transfer.UNPACK_ADDED, self.archive).returncode, 0)
        # Nothing is visible yet, and what the volume has was not unpacked a second time.
        hidden = {name: text for name, text in self.files().items() if name not in self.before}
        self.assertEqual(hidden, {".loaf-restore-a.add/hub/new/model": "n", ".loaf-restore-a.add/top/model": "t"})
        self.assertEqual(self.run_script(transfer.MARK_ADDED).returncode, 0)
        for _ in range(2):
            # A second run, as after an interruption, changes nothing.
            self.assertEqual(self.run_script(transfer.PLACE_ADDED).returncode, 0)
            self.assertEqual(self.files(), {**self.before, "hub/new/model": "n", "top/model": "t"})
        self.assertEqual(list(self.root.glob(".loaf-*")), [])

    def test_an_export_without_a_database_leaves_the_waiting_passwords_of_an_import_out(self):
        self.write(self.root.with_name("volumes"), {"data/settings/accounts.json": "[]", "data/settings/secrets.json": "secret"})
        for paths, names in ((("data/settings/",), ["data/", "data/settings/"]),
                             (("data/settings/accounts.json",), ["data/", "data/settings/", "data/settings/accounts.json"])):
            command = transfer.volume_command(namespace="loaf-t", volumes={"loaf-t-luntu": "data"}, paths=paths)
            start = command.index("--ignore-failed-read")
            made = subprocess.run(["tar", *[word.replace("/transfer", str(self.root.with_name("volumes"))) for word in command[start:]]],
                                  capture_output=True, check=True)
            listed = subprocess.run(["tar", "-tf", "-"], input=made.stdout, capture_output=True, check=True).stdout.decode()
            self.assertEqual(listed.splitlines(), names)

    def test_a_cut_archive_and_a_dropped_import_leave_the_volume_as_it_was(self):
        cut = self.archive.with_name("cut.tar")
        source = self.root.with_name("long")
        self.write(source, {"data/hub/long/model": "x" * 200_000})
        subprocess.run(["tar", "-cf", str(cut), "-C", str(source), "data"], check=True)
        cut.write_bytes(cut.read_bytes()[:100_000])
        self.assertNotEqual(self.run_script(transfer.UNPACK_ADDED, cut).returncode, 0)
        self.assertEqual(self.files(), self.before)
        self.assertEqual(self.run_script(transfer.UNPACK_ADDED, self.archive).returncode, 0)
        self.assertEqual(self.run_script(transfer.DROP_ADDED).returncode, 0)
        self.assertEqual(self.files(), self.before)
        self.assertEqual(list(self.root.glob(".loaf-*")), [])


class PortableSecretTests(unittest.TestCase):
    """Passwords in an encrypted export (CFG-5)."""

    def database(self, name):
        folder = Path(self.folder) / name / "settings"
        folder.mkdir(parents=True)
        db = store.Store(str(folder / "loaf.db"))
        self.addCleanup(db.close)
        return db

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.source = self.database("source")
        self.source.set_secrets({"openlit-password": "openlit-old", "export-password": "export-old", "luntu-guard-key": "guard-old"})
        self.source.write_files(luntu.SECRET_FILES)
        self.source.add_account("admin", accounts.hash_password("Admin-Pass-123"), list(accounts.ALL))
        self.source.add_account("alice", accounts.hash_password("Alice-Pass-123", n=1024), ["r.view"])
        self.source.add_account("gone", accounts.hash_password("Gone-Pass-1234", n=1024), ["r.view"])
        self.source.change_account("gone", {"blocked": True})

    @unittest.skipUnless(importlib.util.find_spec("nacl"), "Needs PyNaCl, which Luntu's image has.")
    @optional("extended")
    def test_only_passwords_that_people_enter_leave_also_when_they_are_encrypted(self):
        plain = self.source.portable_secrets(luntu.SECRET_FILES)
        self.assertEqual(sorted(plain["hashes"]), ["admin", "alice"])
        self.assertEqual(plain["secrets"], {"openlit-password": "openlit-old", "export-password": "export-old"})
        self.source.seal("admin", "Admin-Pass-123")
        self.assertEqual(self.source.portable_secrets(luntu.SECRET_FILES)["secrets"], plain["secrets"])
        self.assertEqual(store.check_portable(json.dumps(plain)), plain)
        self.assertEqual(list(plain["created"]), ["export-password"])
        for broken in ({}, {**plain, "more": 1}, {**plain, "created": {}}, {**plain, "created": {"export-password": "today"}},
                       {**plain, "secrets": {**plain["secrets"], "export-password-x": "y"}}, {**plain, "hashes": {"alice": "plain text"}},
                       {**plain, "secrets": {"luntu-guard-key": "x"}}, {**plain, "secrets": {"export-password": "a\nb"}}):
            with self.assertRaises(store.StoreError, msg=str(broken)):
                store.check_portable(json.dumps(broken))

    def test_a_live_database_gives_new_accounts_their_password_and_keeps_every_present_one(self):
        target = self.database("live")
        target.set_secrets({"openlit-password": "openlit-new", "export-password": "export-new", "luntu-guard-key": "guard-new"})
        target.write_files(luntu.SECRET_FILES)
        target.add_account("admin", accounts.hash_password("Other-Pass-123", n=1024), list(accounts.ALL))
        held = self.source.portable_secrets(luntu.SECRET_FILES)
        entries = [{key: account[key] for key in ("id", "name", "permissions")} for account in self.source.accounts()]
        target.merge_accounts(entries, accounts.NO_ACCOUNT, passwords=held, files=luntu.SECRET_FILES)
        people = {row["name"]: row["blocked"] for row in target.accounts()}
        self.assertEqual(people, {"admin": False, "alice": False, "gone": True})
        self.assertTrue(accounts.verify_password("Other-Pass-123", target.sign_in("admin")[1]))
        self.assertTrue(accounts.verify_password("Alice-Pass-123", target.sign_in("alice")[1]))
        former = next(name for name in target.secrets() if store.FORMER_PASSWORD.fullmatch(name))
        self.assertEqual(target.secrets(), {"openlit-password": "openlit-old", "export-password": "export-old",
                                            "luntu-guard-key": "guard-new", former: "export-new"})
        self.assertEqual(target.service_files("openlit")["openlit-password"], "openlit-old")
        self.assertEqual(target.service_files("export")["export-password"], "export-old")
        self.assertEqual(target.service_files("guard")["luntu-guard-key"], "guard-new")

    # Issue 35: every export password that another one replaces stays with its day, and an import brings its own ones along.
    def test_replaced_export_passwords_stay_with_the_day_of_their_creation(self):
        files = luntu.SECRET_FILES
        days = {"export-password": "2026-12-20T10:00:00Z"}
        self.source.set_secrets({"export-password": "source-1"}, days)
        self.source.renew_secret("export-password", "source-2", files)
        self.assertEqual([(entry["name"], entry["value"]) for entry in self.source.export_passwords(files)],
                         [("export-password", "source-2"), ("export-password-20261220", "source-1")])
        self.assertEqual(self.source.export_passwords(files)[1]["created"], days["export-password"])
        # The same password again is no new one.
        self.source.renew_secret("export-password", "source-2", files)
        self.assertEqual(len(self.source.export_passwords(files)), 2)

        target = self.database("former")
        target.add_account("admin", accounts.hash_password("Other-Pass-123", n=1024), list(accounts.ALL))
        target.set_secrets({"export-password": "target-1"}, days)
        held = store.check_portable(json.dumps(self.source.portable_secrets(files)))
        self.assertEqual(held["created"]["export-password-20261220"], days["export-password"])
        entries = [{key: account[key] for key in ("id", "name", "permissions")} for account in self.source.accounts()]
        for _ in range(2):
            target.merge_accounts(entries, accounts.NO_ACCOUNT, passwords=held, files=files)
            found = {entry["value"]: entry for entry in target.export_passwords(files)}
            self.assertEqual(sorted(found), ["source-1", "source-2", "target-1"])
        self.assertEqual(target.export_passwords(files)[0]["value"], "source-2")
        # Two passwords of one day have names of their own.
        self.assertEqual({found["source-1"]["name"], found["target-1"]["name"]},
                         {"export-password-20261220", "export-password-20261220-2"})
        self.assertEqual(found["target-1"]["created"], days["export-password"])
        self.assertEqual(set(target.service_files("export").values()), {"source-1", "source-2", "target-1"})

        # A former password that becomes the present one again is listed once.
        target.renew_secret("export-password", "target-1", files)
        self.assertEqual(sorted(entry["value"] for entry in target.export_passwords(files)), ["source-1", "source-2", "target-1"])
        name = next(entry["name"] for entry in target.export_passwords(files) if entry["value"] == "source-1")
        target.remove_export_password(name, files)
        self.assertNotIn("source-1", target.service_files("export").values())
        for refused in ("export-password", "openlit-password", name):
            with self.assertRaises(store.StoreError):
                target.remove_export_password(refused, files)

    @unittest.skipUnless(importlib.util.find_spec("nacl"), "Needs PyNaCl, which Luntu's image has.")
    @optional("extended")
    def test_former_export_passwords_work_while_the_secrets_are_encrypted(self):
        files = luntu.SECRET_FILES
        self.source.seal("admin", "Admin-Pass-123")
        self.source.renew_secret("export-password", "sealed-new", files)
        self.assertEqual([entry["value"] for entry in self.source.export_passwords(files)], ["sealed-new", "export-old"])
        self.assertEqual(self.source.secrets(), {})
        self.assertEqual(sorted(value for name, value in self.source.portable_secrets(files)["secrets"].items()
                                if store.is_export_password(name)), ["export-old", "sealed-new"])
        # Without its copy the present one cannot be kept, so it is not replaced either.
        (Path(self.source.path()).parents[1] / "secrets/export/export-password").unlink()
        with self.assertRaisesRegex(store.StoreError, "cannot be kept"):
            self.source.renew_secret("export-password", "lost", files)
        self.source.restore_files(files, "Admin-Pass-123")
        self.source.replace_password("admin", accounts.hash_password("Reset-Pass-123", n=1024), files)
        self.assertEqual([entry["value"] for entry in self.source.export_passwords(files)], ["sealed-new", "export-old"])
        self.assertEqual(len([name for name in self.source.secrets() if store.is_export_password(name)]), 2)

    @optional("extended")
    def test_the_export_password_names_only_an_account_whose_password_makes_it(self):
        held = {**self.source.portable_secrets(luntu.SECRET_FILES), "export_account": "admin"}
        entries = [{key: account[key] for key in ("id", "name", "permissions")} for account in self.source.accounts()]
        for present, expected in ((False, "admin"), (True, None)):
            target = self.database(f"names-{present}")
            if present:
                target.add_account("admin", accounts.hash_password("Other-Pass-123", n=1024), list(accounts.ALL))
            target.merge_accounts(entries, accounts.NO_ACCOUNT, passwords=held, files=luntu.SECRET_FILES)
            self.assertEqual(target.facts().get(store.EXPORT_ACCOUNT), expected)

    @optional("extended")
    def test_the_first_start_takes_the_passwords_and_removes_their_file(self):
        self.source.set_secrets({"export-password": "export-first"}, {"export-password": "2026-11-01T00:00:00Z"})
        self.source.renew_secret("export-password", "export-old", luntu.SECRET_FILES)
        target = self.database("new")
        beside = Path(target.path()).parent
        self.source.export_accounts()
        (beside / "accounts.json").write_bytes((Path(self.source.path()).parent / "accounts.json").read_bytes())
        (beside / "secrets.json").write_text(json.dumps(self.source.portable_secrets(luntu.SECRET_FILES)))
        # No first password is made: the administrator signs in as before.
        self.assertIsNone(luntu.fill(target, {}))
        target.write_files(luntu.SECRET_FILES)
        self.assertEqual(target.export_passwords(luntu.SECRET_FILES), self.source.export_passwords(luntu.SECRET_FILES))
        self.assertTrue(accounts.verify_password("Admin-Pass-123", target.sign_in("admin")[1]))
        self.assertEqual({row["name"]: row["blocked"] for row in target.accounts()}, {"admin": False, "alice": False, "gone": True})
        self.assertEqual(target.secrets()["openlit-password"], "openlit-old")
        self.assertNotIn(accounts.FIRST_PASSWORD, target.secrets())
        self.assertNotEqual(target.secrets()["luntu-guard-key"], "guard-old")
        self.assertEqual(sorted(path.name for path in beside.glob("*.json")), [])

    def test_passwords_never_leave_unencrypted(self):
        with self.assertRaisesRegex(transfer.TransferError, "only in an encrypted export"), \
                mock.patch.object(transfer, "check_export"):
            transfer.backup(Path(self.folder), Path(self.folder) / "x.tar.gz", lambda: None, types=("accounts", "secrets"))
        data = manifest(("accounts", "secrets"))
        with self.assertRaisesRegex(transfer.TransferError, "not encrypted"):
            transfer.validate_manifest(data, transfer.ARCHIVE_VERSION, "x.tar.gz")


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
            self.assertEqual(set(people), {"alice", "bob", "carol"})
            self.assertEqual((people["alice"]["id"], people["alice"]["permissions"]), (alice["id"], ["s.services", "s.view"]))
            self.assertFalse(people["alice"]["blocked"])
            self.assertTrue(accounts.verify_password("alice-pass-123", db.sign_in("alice")[1]))
            self.assertEqual(people["bob"], bob)
            self.assertTrue(people["carol"]["blocked"])
            self.assertEqual(db.sign_in("carol")[1], accounts.NO_ACCOUNT)
            self.assertEqual(db.secrets(), {"luntu-guard-key": "guard-secret", "terminal-key": "terminal-secret"})
            self.assertEqual(db.settings()["openwebui.port"], "3210")

    def test_restoring_never_changes_an_administrator_and_says_what_it_did(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings" / "loaf.db"
            path.parent.mkdir()
            db = store.Store(str(path))
            self.addCleanup(db.close)
            db.add_account("admin", accounts.hash_password("admin-pass-123", n=1024), list(accounts.ALL))
            before = db.accounts()
            path.with_name("accounts.json").write_text(json.dumps([
                {"id": "chief", "name": "admin", "permissions": list(accounts.ALL)},
                {"id": "admin", "name": "nobody", "permissions": []}]), encoding="utf-8")
            output = io.StringIO()
            with mock.patch.dict(os.environ, {store.ENVIRONMENT: str(path)}), redirect_stdout(output):
                luntu.restore_accounts(Path(folder), "loaf", "max (host)")
            self.assertIn("admin.imported. Added under another name", output.getvalue())
            self.assertIn("loaf research ui-account NAME", output.getvalue())
            self.assertIn("an import changes no administrator", output.getvalue())
            self.assertEqual([row for row in db.accounts() if row["id"] == "admin"], before)

    # The copies of the settings and the accounts: one file each, only after a change, without anything secret.
    def test_the_settings_and_the_accounts_are_copied_separately(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Path(folder)
            path = project / "settings" / "loaf.db"
            path.parent.mkdir()
            db = store.Store(str(path))
            self.addCleanup(db.close)
            db.set_secrets({"terminal-key": "terminal-secret"})
            db.save({"openwebui.port": "3210"})
            db.add_account("admin", accounts.hash_password("admin-pass-123", n=1024), list(accounts.ALL))
            scope = SimpleNamespace(project_dir=project, namespace="loaf-x", settings=SimpleNamespace(backup_dir=project / "exports"))
            with mock.patch.dict(os.environ, {store.ENVIRONMENT: str(path)}), redirect_stdout(io.StringIO()):
                first = snapshots.take(scope)
                self.assertEqual([item.name.rsplit("_", 1)[1] for item in first], ["settings.ini", "accounts.json"])
                self.assertEqual(snapshots.take(scope), [])
                db.add_account("bob", accounts.hash_password("bob-pass-123", n=1024), ["r.view"])
                second, = snapshots.take(scope)
                self.assertTrue(second.name.endswith("_accounts.json"))
                for item in (*first, second):
                    text = item.read_text(encoding="utf-8")
                    self.assertFalse("terminal-secret" in text or "scrypt$" in text)
                    self.assertEqual(item.stat().st_mode & 0o777, 0o600)
                self.assertEqual(transfer.read_settings(first[0].read_bytes()), {"openwebui.port": "3210"})
                # Only the newest copies stay, and those of another deployment are not counted.
                other = first[0].with_name("loaf-y_20200101-000000-000000_accounts.json")
                other.write_text("{}")
                with mock.patch.object(snapshots, "KEPT", 2):
                    for number in range(3):
                        db.change_account("bob", {"name": f"bob{number}"})
                        snapshots.take(scope)
                self.assertEqual(len(list(first[0].parent.glob("loaf-x_*_accounts.json"))), 2)
                self.assertTrue(other.exists())
                # A deleted user comes back from the file, blocked.
                newest = max(first[0].parent.glob("loaf-x_*_accounts.json"))
                db.remove_account("bob")
                snapshots.import_accounts(scope, newest)
                self.assertTrue(db.account("bob")["blocked"])
                for name, wanted in (("s.ini", "port = 3210"), ("a.json", '"loaf-accounts"')):
                    snapshots.export(scope, project / name)
                    self.assertIn(wanted, (project / name).read_text())
                for bad in (project / "s.ini", project / "s.txt", project / "none/s.ini"):
                    with self.assertRaises(snapshots.SnapshotError):
                        snapshots.export(scope, bad)
                with self.assertRaisesRegex(snapshots.SnapshotError, "no accounts file"):
                    snapshots.read_accounts(other)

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

    # In the system deployment the host's users and the guard replace each other's copy, also one that stopped halfway.
    def test_a_shared_build_context_stays_writable_for_the_group(self):
        with tempfile.TemporaryDirectory() as folder:
            project, package = Path(folder) / "project", Path(folder) / "package"
            context = project / "data/luntu-package"
            context.mkdir(parents=True)
            context.parent.chmod(0o2770)
            (context / "stale").mkdir()
            (package / "data/docker").mkdir(parents=True)
            (package / "cli.py").write_text("x", encoding="utf-8")
            with mock.patch.object(assets, "DATA_DIR", package / "data"), \
                    mock.patch.object(transfer, "release_executable", side_effect=transfer.TransferError("none")):
                inode = context.stat().st_ino
                luntu.package_context(project)
                self.assertEqual(context.stat().st_ino, inode, "the guard's mount must stay")
                self.assertEqual(sorted(path.name for path in context.iterdir()), ["cli.py", "data"])
                with mock.patch.object(luntu.shutil, "copy2", side_effect=OSError("full")), self.assertRaises(OSError):
                    luntu.package_context(project)
                luntu.package_context(project)
            for path in (context, context / "data", context / "data/docker"):
                self.assertEqual(path.stat().st_mode & 0o2070, 0o2070, path)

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
        # The guard runs what the tests queue in the default namespace: it must neither see nor stop its live services. Patched
        # before the server starts, so that the worker of the guard ends first.
        for target, name, options in ((cli, "running_services", {"return_value": set()}),
                                      (transfer, "restore", {"side_effect": transfer.TransferError("not in a test")})):
            patcher = mock.patch.object(target, name, **options)
            patcher.start()
            self.addCleanup(patcher.stop)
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
        self.assertEqual(set(data), {"dir", "writable", "launcher", "encrypt", "parts", "backups", "running"})
        self.assertFalse(data["encrypt"])
        self.assertEqual([entry["name"] for entry in data["backups"]], [NAME])
        self.assertEqual([group["id"] for group in data["parts"]], GROUP_IDS)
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
        self.assertEqual([item["type"] for item in data["details"]["items"]], ["config", "accounts"])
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

    async def test_the_guard_keeps_an_entered_export_password_until_its_export(self):
        async def enter(password, account="admin"):
            answer = await self.call("POST", "/auth/backups/password", account=account, key="gate-secret",
                                     body={"password": password})
            return answer.status, await answer.json()

        self.assertEqual((await enter("Entered-Password-1", account="viewer"))[0], 403)
        for weak in ("short", "onlylowercaseletters", "", None):
            self.assertEqual((await enter(weak))[0], 400, weak)
        status, data = await enter("Entered-Password-1")
        self.assertEqual((status, list(data)), (200, ["entered"]))
        self.assertEqual(backups.ENTERED.take(data["entered"]), "Entered-Password-1")
        self.assertNotIn("Entered-Password-1", str(self.store.audit_events(100)) + str(self.store.commands(100, None)))

    async def test_the_locks_view_names_the_saved_password_of_each_encrypted_export(self):
        marks = ({NAME: "mark"}, [])
        with mock.patch.object(self.guard.locks, "pending", return_value=marks) as pending, \
                mock.patch.object(self.guard.locks, "answer", return_value={NAME: "export-password"}):
            self.store.set_secrets({"export-password": "x", "openlit-password": "y"})
            answer = await self.call("GET", "/system/backups/locks", account="viewer")
            self.assertEqual((answer.status, await answer.json()), (200, {"locks": {NAME: "export-password"}}))
            self.assertEqual(list(pending.call_args.args[1]), ["export-password"])
            self.assertEqual((await self.call("GET", "/system/backups/locks", account="nobody")).status, 403)

    async def test_a_queued_restore_keeps_the_permissions_of_its_account(self):
        body = {"type": "backup.restore", "name": NAME, "parts": ["accounts"]}
        answer = await self.call("POST", "/system/commands", body=body)
        self.assertEqual(answer.status, 202, await answer.text())
        row = self.store.command(int((await answer.json())["id"]))
        # The guard checks the stored command again before it runs.
        self.assertIn("x.users", row["arguments"]["_permissions"])
        self.assertNotIn("_permissions", commands.command_text(row["type"], row["arguments"]))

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
