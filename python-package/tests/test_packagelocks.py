# tests/test_packagelocks.py - Hash locks of the released packages that images build from (GEN-6).
"""MCPO, Docling, Data-Juicer and gitleaks: the shipped locks match the shipped releases, a stored lock serves only its
own release, offline without a lock refuses by naming the command, and a failed re-lock changes nothing."""

from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from loaf import cli, config, controls, packagelocks, services, system, transfer
from tests import DATA

LOCKS = packagelocks.LOCKS
PIP_LOCKS = ("mcpo", "docling", "datajuicer")


def lock_text(lock: packagelocks.Lock, version: str) -> str:
    if lock.id == "gitleaks":
        return f"gitleaks {version} sha256:" + "cd" * 32 + "\n"
    package = {"datajuicer": "py-data-juicer"}.get(lock.id, lock.id)
    return f"{package}=={version} \\\n    --hash=sha256:" + "ab" * 32 + "\n"


class PackageLockTests(unittest.TestCase):
    def test_shipped_releases_match_the_shipped_locks(self):
        for lock in LOCKS.values():
            with self.subTest(lock=lock.id), TemporaryDirectory() as folder:
                self.assertEqual(packagelocks.locked_version(lock, lock.directory / lock.shipped), lock.shipped_version)
                self.assertEqual(packagelocks.lock_for(lock, lock.shipped_version, [Path(folder)]),
                                 (lock.directory, lock.shipped))

    def test_the_dockerfile_defaults_and_compose_follow_the_settings(self):
        text = (DATA / "docker/dataprep/Dockerfile").read_text(encoding="utf-8")
        compose = (DATA / "compose.yml").read_text(encoding="utf-8")
        sha = packagelocks.gitleaks_sha256(LOCKS["gitleaks"].directory / "gitleaks.lock")
        base = f"{config.DATAPREP_IMAGE}@sha256:{config.DATAPREP_IMAGE_HASH}"
        for part in (f"ARG PYTHON_IMAGE={base}", f"ARG DOCLING_VERSION={config.DOCLING_VERSION}",
                     f"ARG DATAJUICER_VERSION={config.DATAJUICER_VERSION}", f"ARG GITLEAKS_VERSION={config.GITLEAKS_VERSION}",
                     f"ARG GITLEAKS_SHA256={sha}"):
            self.assertIn(part, text)
        for part in (base, f"LOAF_INI_DOCLING_VERSION:-{config.DOCLING_VERSION}", f"LOAF_INI_DATAJUICER_VERSION:-{config.DATAJUICER_VERSION}",
                     f"LOAF_INI_GITLEAKS_VERSION:-{config.GITLEAKS_VERSION}", sha):
            self.assertIn(part, compose)
        self.assertIn(f"docling=={config.DOCLING_VERSION}\n", (DATA / "docker/dataprep/docling.in").read_text(encoding="utf-8"))
        self.assertIn(f"py-data-juicer=={config.DATAJUICER_VERSION}\n",
                      (DATA / "docker/dataprep/datajuicer.in").read_text(encoding="utf-8"))

    def test_version_settings_accept_releases_only(self):
        for field in ("mcpo_version", "docling_version", "datajuicer_version", "gitleaks_version"):
            for text in ("0.0.30", "1.2", "8.30.1"):
                self.assertEqual(config.convert("images", field, text), (field, text))
            for text in ("", "latest", "0.0.30 ", ">=0.0.21", "0.0.21; rm", "00.1", "1.2.3.4.5"):
                with self.subTest(field=field, text=text), self.assertRaises(ValueError):
                    config.convert("images", field, text)

    def test_stored_lock_serves_only_its_own_release(self):
        for lock in LOCKS.values():
            with self.subTest(lock=lock.id), TemporaryDirectory() as folder:
                config_dir = Path(folder)
                self.assertIsNone(packagelocks.lock_for(lock, "9.0.1", [config_dir]))
                (config_dir / lock.stored).write_text(lock_text(lock, "9.0.1"), encoding="utf-8")
                self.assertEqual(packagelocks.lock_for(lock, "9.0.1", [config_dir]), (config_dir, lock.stored))
                self.assertIsNone(packagelocks.lock_for(lock, "9.0.2", [config_dir]))
                (config_dir / lock.stored).write_text("\n".join(lock_text(lock, "9.0.1").splitlines()[:1]).split(" sha256")[0]
                                                      .replace(" \\", "") + " \\\n", encoding="utf-8")  # no hash
                self.assertIsNone(packagelocks.lock_for(lock, "9.0.1", [config_dir]))

    def test_offline_without_a_lock_refuses_naming_the_command_and_changes_nothing(self):
        for lock in LOCKS.values():
            with self.subTest(lock=lock.id), TemporaryDirectory() as folder, patch("subprocess.run") as run:
                with self.assertRaisesRegex(packagelocks.LockError, lock.command):
                    packagelocks.ensure_lock(lock, "9.0.1", [Path(folder)], Path(folder), online=False)
                run.assert_not_called()
                self.assertEqual(list(Path(folder).iterdir()), [])

    def test_online_relock_writes_the_lock_and_a_failure_writes_nothing(self):
        for lock in LOCKS.values():
            def produce(command, **_):
                destination = next(part for part in command if part.startswith("type=local,dest=")).split("dest=")[1]
                (Path(destination) / lock.produced).write_text(lock_text(lock, "9.0.1"), encoding="utf-8")
                return subprocess.CompletedProcess(command, 0, "", "")

            with self.subTest(lock=lock.id), TemporaryDirectory() as folder:
                config_dir = Path(folder) / "config"
                with patch("subprocess.run", side_effect=produce) as run:
                    found = packagelocks.ensure_lock(lock, "9.0.1", [config_dir], config_dir, online=True, base="python:x@sha256:1")
                self.assertEqual(found, (config_dir, lock.stored))
                command = run.call_args.args[0]
                self.assertIn(f"{lock.arg}=9.0.1", command)
                self.assertIn(lock.target, command)
                self.assertIn("PYTHON_IMAGE=python:x@sha256:1", command)
                self.assertEqual(packagelocks.locked_version(lock, config_dir / lock.stored), "9.0.1")
                self.assertEqual(sorted(path.name for path in config_dir.iterdir()), [lock.stored])

                other = Path(folder) / "other"
                failed = subprocess.CompletedProcess([], 1, "", "no matching distribution")
                with patch("subprocess.run", return_value=failed), self.assertRaisesRegex(packagelocks.LockError, "could not be locked"):
                    packagelocks.relock(lock, "9.9.9", other)
                self.assertFalse(other.exists())

    def test_build_passes_each_lock_to_compose(self):
        compose = cli.Compose(Path("."), settings=config.Settings())
        for name in ("LOAF_MCPO_LOCK_DIR", "LOAF_DOCLING_LOCK_DIR", "LOAF_DATAJUICER_LOCK_FILE", "LOAF_GITLEAKS_SHA256"):
            self.assertNotIn(name, compose.variables())
        with TemporaryDirectory() as folder:
            (Path(folder) / "gitleaks.lock").write_text(lock_text(LOCKS["gitleaks"], "9.0.1"), encoding="utf-8")
            compose.locks = {"mcpo": (Path("/settings"), "mcpo.lock"), "docling": (Path("/other"), "docling.lock"),
                             "gitleaks": (Path(folder), "gitleaks.lock")}
            variables = compose.variables()
        self.assertEqual((variables["LOAF_MCPO_LOCK_DIR"], variables["LOAF_MCPO_LOCK_FILE"]), ("/settings", "mcpo.lock"))
        self.assertEqual((variables["LOAF_DOCLING_LOCK_DIR"], variables["LOAF_DOCLING_LOCK_FILE"]), ("/other", "docling.lock"))
        self.assertEqual(variables["LOAF_GITLEAKS_SHA256"], "cd" * 32)
        self.assertEqual(variables["LOAF_INI_DATAPREP_IMAGE"], f"{config.DATAPREP_IMAGE}@sha256:{config.DATAPREP_IMAGE_HASH}")

    def test_prepare_refuses_an_unlocked_release_offline_before_building(self):
        with TemporaryDirectory() as folder:
            settings = config.Settings(docling_version="9.0.1", online=False)
            scope = type("S", (), {"settings": settings, "layer_dirs": [Path(folder)], "config_dir": Path(folder),
                                   "system_mode": False})()
            compose = cli.Compose(Path("."), settings=settings)
            with self.assertRaisesRegex(config.ConfigError, "loaf upgrade dataprep"):
                cli.prepare_locks(scope, compose, [services.IMAGE["dataprep"]])
            self.assertEqual(compose.locks, {})
            cli.prepare_locks(scope, compose, [services.IMAGE["swift"]])
            self.assertEqual(compose.locks, {})

    def test_config_export_carries_every_lock(self):
        with TemporaryDirectory() as folder:
            config_dir = Path(folder)
            for lock in LOCKS.values():
                (config_dir / lock.stored).write_text(lock_text(lock, "9.0.1"), encoding="utf-8")
            (config_dir / "luntu.ini").write_text("[images]\nmcpo_version = 9.0.1\n", encoding="utf-8")
            names = sorted(name for _, name in transfer.config_entries(config_dir))
            self.assertEqual(names, sorted(["config/luntu.ini", *(f"config/{lock.stored}" for lock in LOCKS.values())]))
            with TemporaryDirectory() as out:
                transfer.archive_config(config_dir, Path(out) / "config.tar")
                with tarfile.open(Path(out) / "config.tar") as archive:
                    transfer.check_file_members(archive.getmembers(), "config", "config.tar")


class ImagePinTests(unittest.TestCase):
    """The pin settings of an image with a base and releases (dataprep) and of one with a single release (MCPO)."""

    def setUp(self):
        self.settings = config.Settings()
        self.defaults = {f"images.{name}": getattr(self.settings, name) for name in
                         ("mcpo_version", "dataprep_image", "dataprep_image_hash", "docling_version", "datajuicer_version",
                          "gitleaks_version")}
        self.dataprep, self.mcpo = services.IMAGE["dataprep"], services.IMAGE["mcpo"]

    def test_the_base_of_dataprep_pins_like_other_bases(self):
        reference = "python:3.12-slim-bookworm@sha256:" + "ab" * 32
        self.assertEqual(controls.pinned_settings(self.dataprep, self.settings, reference),
                         {"images.dataprep_image": "python:3.12-slim-bookworm", "images.dataprep_image_hash": "ab" * 32})
        with self.assertRaises(config.ConfigError):
            controls.pinned_settings(self.dataprep, self.settings, "9.0.1")

    def test_a_named_release_pins_one_setting_and_mcpo_needs_no_name(self):
        self.assertEqual(controls.pinned_settings(self.dataprep, self.settings, "9.0.1", "docling"), {"images.docling_version": "9.0.1"})
        self.assertEqual(controls.pinned_settings(self.mcpo, self.settings, "0.0.30"), {"images.mcpo_version": "0.0.30"})
        for image, version in ((self.dataprep, "mcpo"), (self.dataprep, "nope"), (self.mcpo, "docling")):
            with self.subTest(version=version), self.assertRaises(config.ConfigError):
                controls.pinned_settings(image, self.settings, "9.0.1", version)
        with self.assertRaises(ValueError):
            controls.pinned_settings(self.dataprep, self.settings, "latest", "docling")

    def test_unpin_returns_one_release_or_everything(self):
        self.assertEqual(controls.shipped_settings(self.dataprep, self.settings, self.defaults, "gitleaks"),
                         {"images.gitleaks_version": config.GITLEAKS_VERSION})
        self.assertEqual(set(controls.shipped_settings(self.dataprep, self.settings, self.defaults)),
                         {"images.dataprep_image", "images.dataprep_image_hash", "images.docling_version",
                          "images.datajuicer_version", "images.gitleaks_version"})
        self.assertEqual(controls.shipped_settings(self.mcpo, self.settings, self.defaults), {"images.mcpo_version": config.MCPO_VERSION})

    def test_a_release_change_needs_a_build_and_recreates_the_runner(self):
        self.assertIn("docling_version", self.dataprep.build_fields)
        self.assertIn("dataprep_image_hash", self.dataprep.build_fields)
        self.assertEqual(self.dataprep.locks, ("docling", "datajuicer", "gitleaks"))
        self.assertEqual(self.mcpo.locks, ("mcpo",))
        for key in ("images.docling_version", "images.dataprep_image", "images.mcpo_version"):
            self.assertIn(key, controls.ELSEWHERE)


if __name__ == "__main__":
    unittest.main()
