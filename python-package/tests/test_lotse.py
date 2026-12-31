# tests/test_lotse.py - the Lotse release that loaf carries, its plugins and its copy into the training volume (LTS-1 to LTS-3).
"""Pure tests of loaf.lotse and the settings around it; the copy's helper container is a mocked subprocess."""

import hashlib
import io
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest import mock

from loaf import config, controls, insight, lotse, luntu, training

PLUGIN = ('ID = "my-loss"\nMANIFEST = {"slot": "loss", "title": "My loss", "summary": "A loss.", "commands": ["sft"], '
          '"methods": ["lora"], "hooks": ["loss"]}\n')


def settings(**changes) -> config.Settings:
    return config.Settings(**{"research_training_enabled": True, **changes})


class ReleaseTests(unittest.TestCase):
    def test_the_shipped_release_is_the_pinned_one(self):
        pin = lotse.verify()
        self.assertEqual((pin["name"], pin["files"]), ("lotse", len(lotse.package_files(lotse.PACKAGE_DIR))))
        self.assertRegex(pin["sha256"], r"^[0-9a-f]{64}$")
        self.assertTrue(pin["swift"])

    def test_the_digest_is_that_of_sha256sum_and_follows_every_byte(self):
        folder = Path(tempfile.mkdtemp(prefix="lotse-tree-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "modules").mkdir()
        (folder / "__pycache__").mkdir()
        (folder / "a.py").write_text("A = 1\n")
        (folder / "modules" / "b.py").write_text("B = 2\n")
        (folder / "__pycache__" / "c.py").write_text("ignored\n")
        (folder / "notes.txt").write_text("ignored\n")
        lines = "".join(f"{hashlib.sha256(text.encode()).hexdigest()}  {name}\n"
                        for name, text in (("a.py", "A = 1\n"), ("modules/b.py", "B = 2\n")))
        self.assertEqual(lotse.tree_digest(folder), hashlib.sha256(lines.encode()).hexdigest())
        (folder / "a.py").write_text("A = 3\n")
        self.assertNotEqual(lotse.tree_digest(folder), hashlib.sha256(lines.encode()).hexdigest())

    def test_a_changed_release_is_refused(self):
        with mock.patch.object(lotse, "pin", return_value={**lotse.pin(), "sha256": "0" * 64}):
            with self.assertRaisesRegex(lotse.LotseError, "differs from its pin"):
                lotse.verify()

    def test_the_manifest_lists_valid_plugins_without_running_them_and_names_broken_ones(self):
        folder = Path(tempfile.mkdtemp(prefix="lotse-plugins-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "my_loss.py").write_text(PLUGIN + "raise SystemExit('ran')\n")
        (folder / "broken.py").write_text("ID = 3\n")
        manifest = lotse.release_manifest(folder)
        self.assertEqual((manifest["lotse"], manifest["swift"]), (lotse.pin()["version"], lotse.pin()["swift"]))
        plugin = next(m for m in manifest["modules"] if m["id"] == "my-loss")
        self.assertEqual((plugin["source"], plugin["plugin"]), ("plugin", "my_loss.py"))
        self.assertEqual(len(manifest["plugin_problems"]), 1)
        self.assertIn("broken.py", manifest["plugin_problems"][0])
        self.assertFalse(any(m.get("source") == "plugin" for m in lotse.release_manifest(None)["modules"]))


class PluginCopyTests(unittest.TestCase):
    def setUp(self):
        self.project = Path(tempfile.mkdtemp(prefix="lotse-project-"))
        self.addCleanup(shutil.rmtree, self.project, ignore_errors=True)
        self.plugins = self.project / "plugins"
        self.plugins.mkdir()
        (self.plugins / "my_loss.py").write_text(PLUGIN)

    def test_plugin_files_are_plain_python_files_of_the_folder(self):
        (self.plugins / "_private.py").write_text("x")
        (self.plugins / "readme.md").write_text("x")
        (self.plugins / "linked.py").symlink_to(self.plugins / "my_loss.py")
        self.assertEqual([p.name for p in lotse.plugin_files(self.plugins)], ["my_loss.py"])
        self.assertEqual(lotse.plugin_files(None), [])
        with self.assertRaisesRegex(lotse.LotseError, "is not a folder"):
            lotse.plugin_files(self.project / "missing")

    def test_a_relative_folder_resolves_in_the_project(self):
        self.assertIsNone(lotse.plugins_dir(self.project, settings()))
        self.assertEqual(lotse.plugins_dir(self.project, settings(research_ui_lotse_plugins=Path("plugins"))),
                         self.plugins.resolve())

    def test_the_archive_holds_the_release_and_exactly_the_present_plugins(self):
        release = lotse.pin()
        before = lotse.install_digest(release, lotse.plugin_files(self.plugins))
        with tarfile.open(fileobj=io.BytesIO(lotse.archive(release, lotse.plugin_files(self.plugins), before))) as tar:
            names = tar.getnames()
            self.assertEqual(tar.extractfile("DIGEST").read().decode().strip(), before)
            self.assertTrue(all(member.isfile() or member.isdir() for member in tar.getmembers()))
        self.assertIn("plugins/my_loss.py", names)
        self.assertIn("release/lotse/manifest.py", names)
        self.assertIn("release.json", names)
        (self.plugins / "my_loss.py").unlink()
        after = lotse.install_digest(release, lotse.plugin_files(self.plugins))
        self.assertNotEqual(before, after)
        with tarfile.open(fileobj=io.BytesIO(lotse.archive(release, [], after))) as tar:
            self.assertFalse([name for name in tar.getnames() if name.startswith("plugins/") and name != "plugins"])

    def test_install_streams_the_archive_into_a_helper_without_network(self):
        chosen = settings(research_ui_lotse_plugins=Path("plugins"))
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"", b"")) as run:
            digest = lotse.install(self.project, "loaf-lx", chosen, image="loaf/luntu:lx")
        command = run.call_args.args[0]
        self.assertEqual(command[:len(luntu.HELPER)], list(luntu.HELPER))
        self.assertIn("loaf-lx-models-training:/runs", command)
        self.assertEqual((command[-1], digest), (lotse.current_digest(self.project, chosen), digest))
        self.assertIn("none", command)
        with tarfile.open(fileobj=io.BytesIO(run.call_args.kwargs["input"])) as tar:
            self.assertIn("plugins/my_loss.py", tar.getnames())
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1, b"", b"tar: no space")):
            with self.assertRaisesRegex(lotse.LotseError, "no space"):
                lotse.install(self.project, "loaf-lx", chosen, image="loaf/luntu:lx")

    def test_the_guard_refuses_a_plugin_folder_that_it_cannot_see(self):
        with mock.patch.object(luntu, "visible", return_value=False), mock.patch.object(subprocess, "run") as run:
            with self.assertRaisesRegex(lotse.LotseError, "outside the project"):
                lotse.install(self.project, "loaf-lx", settings(research_ui_lotse_plugins=Path("/elsewhere")),
                              image="x")
        run.assert_not_called()

    def test_the_configuration_page_names_plugins_and_their_problems(self):
        (self.plugins / "broken.py").write_text("ID = 3\n")
        found = lotse.report(self.project, settings(research_ui_lotse=True, research_ui_lotse_plugins=Path("plugins")))
        self.assertEqual((found["enabled"], found["version"]), (True, lotse.pin()["version"]))
        self.assertEqual([p["id"] for p in found["plugins"]], ["my-loss"])
        self.assertEqual(len(found["plugin_problems"]), 1)
        missing = lotse.report(self.project, settings(research_ui_lotse_plugins=Path("gone")))
        self.assertIn("is not a folder", missing["error"])


class SettingTests(unittest.TestCase):
    def test_lotse_is_off_by_default_and_needs_research(self):
        defaults = config.Settings()
        self.assertEqual((defaults.research_ui_lotse, defaults.research_ui_lotse_plugins), (False, None))
        self.assertIn("needs Research", insight.problem(config.Settings(research_ui_lotse=True)))
        self.assertIsNone(insight.problem(settings(research_ui_lotse=True)))
        self.assertIsNone(lotse.current_digest(Path("/"), config.Settings()))

    def test_the_settings_are_on_the_configuration_page_and_recreate_luntu(self):
        self.assertIn("luntu.lotse", controls.ROWS)
        self.assertIn("luntu.lotse_plugins", controls.ROWS)
        self.assertTrue(controls.changes_luntu(settings(), settings(research_ui_lotse=True)))
        self.assertEqual(set(controls.recreated(["luntu.lotse"])), set(controls.recreated(["luntu.prepare"])))

    def test_the_guard_sees_the_plugin_folder_only_when_one_is_set(self):
        names = lambda chosen: [path.name for path in insight.compose_files(chosen)]  # noqa: E731
        self.assertNotIn("compose.research-lotse-plugins.yml", names(settings()))
        self.assertIn("compose.research-lotse-plugins.yml", names(settings(research_ui_lotse_plugins=Path("p"))))
        self.assertNotIn("compose.research-lotse-plugins.yml",
                         names(config.Settings(research_ui_lotse_plugins=Path("p"))))
        self.assertTrue(training.enabled(settings()))


if __name__ == "__main__":
    unittest.main()
