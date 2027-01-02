"""Exercise cleanup with an isolated checkout and XDG data directory."""

from contextlib import redirect_stderr, redirect_stdout
import gzip
import io
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from loaf import cli, locks, transfer
from tests import ROOT, StockDefaultsTestCase, git_fixture_environment


class IdleNetworkTests(unittest.TestCase):
    """Starting and stopping remove the namespace's networks that no container uses (issue 23); each network stays its own boundary."""

    LISTING = ("loaf-x_inference inference\nloaf-x_research-ui research-ui\nloaf-x_research-online research-online\n"
               "loaf-x_web web\nloaf-x-terminal-1 \n")

    def stop(self, users, online=False):
        calls = []

        def run(command, **options):
            calls.append(command)
            if command[:3] == ["docker", "network", "ls"]:
                return subprocess.CompletedProcess(command, 0, self.LISTING, "")
            if command[:2] == ["docker", "ps"]:
                return subprocess.CompletedProcess(command, 0, users.get(command[-1].removeprefix("network="), ""), "")
            return subprocess.CompletedProcess(command, 0, "", "")

        compose = cli.Compose(Path("/"), namespace="loaf-x")
        with patch("loaf.cli.subprocess.run", run):
            compose.remove_idle_networks({}, online=online)
        return [command[-1] for command in calls if command[:3] == ["docker", "network", "rm"]], calls

    def test_only_unused_compose_networks_go(self):
        removed, calls = self.stop({"loaf-x_web": "abc123\n"})
        self.assertEqual(removed, ["loaf-x_inference", "loaf-x_research-ui"])
        # The labeled listing is the only source of names: nothing else is touched.
        self.assertIn("label=com.docker.compose.project=loaf-x", calls[0][4])

    def test_every_network_in_use_stays(self):
        removed, _ = self.stop({name: "id\n" for name in ("loaf-x_inference", "loaf-x_research-ui", "loaf-x_web")})
        self.assertEqual(removed, [])

    def test_the_online_network_goes_only_with_the_runner(self):
        names = lambda online: [command[-1] for command in self.stop({}, online=online)[1]
                                if command[:3] == ["docker", "network", "rm"]]
        self.assertNotIn("loaf-x_research-online", names(False))
        self.assertIn("loaf-x_research-online", names(True))

    def test_starts_and_container_removing_steps_clean_up(self):
        from loaf.deployment import Step

        compose = cli.Compose(Path("/"), namespace="loaf-x")
        for step, expected in ((Step(("research",), ("rm", "--stop", "--force", "luntu-runner"), "", removes_containers=True), 1),
                               (Step(("research",), ("stop", "luntu-runner"), ""), 0), (Step(("research",), ("up", "-d"), ""), 1)):
            with self.subTest(arguments=step.arguments), patch("loaf.cli.subprocess.run"), \
                    patch.object(cli.Compose, "remove_idle_networks") as idle:
                compose.execute(step)
                self.assertEqual(idle.call_count, expected)


# CLN-1
class CleanupTests(StockDefaultsTestCase):
    # Build a throwaway git checkout with an isolated XDG runtime cache.
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="loaf clean ")
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name).resolve()
        self.project = base / "project"
        self.project.mkdir()
        self.home = base / "data"
        self.runtime = self.home / "loaf"
        data = self.runtime / "runtime/hash/python/lib/python3.13/site-packages/loaf/data"
        data.mkdir(parents=True)
        self.put(data / "compose.yml")

        environment = dict(git_fixture_environment(), XDG_DATA_HOME=str(self.home), LOAF_RUNTIME_LOCK_FD="")
        env = patch.dict(os.environ, environment, clear=True)
        env.start()
        self.addCleanup(env.stop)

        stored = patch("loaf.cli.luntu.stored_settings", return_value=None)
        stored.start()
        self.addCleanup(stored.stop)

        shutil.copyfile(ROOT / ".gitignore", self.project / ".gitignore")
        self.put(self.project / "python-package/src/loaf/__init__.py")
        self.put(self.project / "python-package/pyproject.toml")
        self.put(self.project / "config/luntu.ini", b"[openwebui]\nport = 8818\n")
        self.git("init", "-q")
        self.git("add", ".")
        self.git("-c", "user.name=Test", "-c", "user.email=test@localhost", "commit", "-qm", "Initial checkout")

    # Thin git helper scoped to the fixture checkout.
    def git(self, *arguments):
        return subprocess.check_output(["git", *arguments], cwd=self.project)

    # Write a fixture file, creating its parent directories as needed.
    def put(self, path, data=b"fixture"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    # Run `loaf clean` and return its status plus combined output.
    def invoke(self, *arguments):
        with redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
            result = cli.main(["--project-dir", str(self.project), "clean", *arguments])
        return result, stdout.getvalue() + stderr.getvalue()

    # Default cleanup removes runtime and temporary caches but keeps downloads.
    def test_clean_removes_runtime_and_temporaries(self):
        staged = self.put(self.project / "data/exports/.loaf-backup-dead/users.tar")
        bytecode = self.put(self.project / "python-package/src/loaf/__pycache__/cli.pyc")
        download = self.put(self.project / "data/install-cache/wheels/.loaf-wheels-dead/package.whl")
        self.put(self.runtime / ".build-interrupted/python.tar.gz")
        self.put(self.runtime / "runtime/resource.dat.gz", gzip.compress(b"data, not an archive"))
        editable = self.put(self.project / "data/.venv/pyvenv.cfg")
        cache = self.put(self.project / "data/install-cache/wheels/setuptools.whl")
        self.assertEqual(self.invoke("--dry-run")[0], 0)
        self.assertTrue(self.runtime.is_dir())
        self.assertTrue(staged.is_file())
        self.assertFalse((self.project / "data" / locks.PROJECT_LOCK).exists())
        self.assertEqual(self.invoke()[0], 0)
        for path in (self.runtime, staged, bytecode, download):
            self.assertFalse(path.exists(), path)
        self.assertTrue(editable.is_file())
        self.assertTrue(cache.is_file())

    # The test cache goes with the power-loss image that it names; other image names in a record stay.
    def test_clean_removes_the_test_cache_and_its_image(self):
        model = self.put(self.project / "data/tests/cache/browser/chat/granite.gguf")
        self.put(self.project / "data/tests/cache/power-loss.image", b"loaf-power-loss:0123456789ab\n")
        self.put(self.project / "data/tests/cache/browser.image", b"loaf-workflow-browser:ba9876543210\n")
        self.put(self.project / "data/tests/cache/other.image", b"loaf/luntu:latest\n")
        self.put(self.project / "data/tests/cache/swift-cpu.image", b"loaf-test-swift-cpu:00112233aabb\n")
        kept = self.put(self.project / "data/tests/runtime_measurements.json", b"{}")
        docker = []
        real = subprocess.run

        def run(command, *args, **kwargs):
            if command[0] != "docker":
                return real(command, *args, **kwargs)
            docker.append(command)
            return subprocess.CompletedProcess(command, 0)

        with patch("loaf.cleanup.subprocess.run", run):
            code, output = self.invoke("--dry-run")
            self.assertEqual(code, 0)
            self.assertIn("Would remove the Docker image loaf-power-loss:0123456789ab", output)
            self.assertEqual(docker, [])
            code, output = self.invoke()
        self.assertEqual(code, 0, output)
        self.assertEqual(docker, [["docker", "image", "rm", "loaf-workflow-browser:ba9876543210"],
                                  ["docker", "image", "rm", "loaf-power-loss:0123456789ab"],
                                  ["docker", "image", "rm", "loaf-test-swift-cpu:00112233aabb"]])
        self.assertFalse(model.exists())
        self.assertTrue(kept.is_file())

    # A full clean preserves user data, config, credentials, backups and git state.
    def test_full_keeps_git_config_credentials_and_backups(self):
        overrides = b"[openwebui]\nport = 8819\n[open_terminal]\nsecret_file = python-package/dist/private\n"
        self.put(self.project / "config/luntu.ini", overrides)
        key = self.put(self.project / "config/secrets/terminal-server.secret")
        other_secret = self.put(self.project / "config/secrets/research-ui-accounts.secret")
        custom_key = self.put(self.project / "python-package/dist/private")
        source = self.put(self.project / "working-notes")
        self.put(self.project / "data/.venv/pyvenv.cfg")
        self.put(self.project / "data/install-cache/wheels/setuptools.whl")
        self.put(self.project / "data/install-cache/deb/docker/example.deb")
        self.put(self.project / "python-package/build/launcher")
        backup = self.put(self.project / "exports/saved/backup.json")
        dist_backup = self.put(self.project / "data/dist/another-models.data")
        with tarfile.open(dist_backup, "w:gz") as payload:
            entry = tarfile.TarInfo("models")
            entry.type = tarfile.DIRTYPE
            payload.addfile(entry)
        custom_archive = dist_backup.read_bytes()
        temp_backup = self.put(self.project / ".loaf-backup-kept.tar.gz")
        tracked = self.put(self.project / "python-package/src/local_ai_ferry.egg-info/note")
        self.git("add", "-f", str(tracked.relative_to(self.project)))
        before = self.git("status", "--porcelain")
        self.assertEqual(self.invoke("--full", "--force")[0], 0)
        # An old secret_file path is ignored: only the settings folder is kept, not arbitrary paths.
        for path in (key, other_secret, source, backup, temp_backup, tracked):
            self.assertEqual(path.read_bytes(), b"fixture")
        self.assertFalse(custom_key.exists())
        self.assertEqual(dist_backup.read_bytes(), custom_archive)
        self.assertEqual((self.project / "config/luntu.ini").read_bytes(), overrides)
        self.assertEqual(self.git("status", "--porcelain"), before)
        for path in ("data/.venv", "data/install-cache", "python-package/build"):
            self.assertFalse(os.path.lexists(self.project / path), path)

    def test_full_keeps_an_earlier_virtualenv_and_the_exports(self):
        earlier = self.put(self.project / ".venv/pyvenv.cfg")
        export = self.put(self.project / "data/exports/saved/notes")
        self.assertNotIn("earlier release", self.invoke()[1])
        status, output = self.invoke("--full", "--force")
        self.assertEqual(status, 0)
        self.assertIn(f"Keep {self.project / '.venv'}: a virtualenv of an earlier release", output)
        self.assertTrue(earlier.is_file() and export.is_file())

    # Without a checkout manifest, release paths under data/dist are still user data.
    def test_full_keeps_checkout_release_paths_in_a_portable_project(self):
        (self.project / "python-package/pyproject.toml").unlink()
        unrelated = self.put(self.project / "data/dist/saved-file.txt")
        environment = self.put(self.project / "data/.venv/pyvenv.cfg")
        self.assertEqual(self.invoke("--full", "--force")[0], 0)
        self.assertEqual(unrelated.read_bytes(), b"fixture")
        self.assertTrue(environment.is_file())

    # Offline hosts cannot re-download installers, so their removal needs consent.
    def test_full_asks_before_removing_installers_an_offline_host_cannot_download(self):
        cached = self.put(self.project / "data/install-cache/wheels/setuptools.whl")
        release = self.put(self.project / "data/dist/loaf")
        self.put(self.project / "data/.venv/pyvenv.cfg")
        # Without a terminal and without --force, the installers stay.
        with patch("sys.stdin.isatty", return_value=False):
            status, output = self.invoke("--full")
        self.assertEqual(status, 0, output)
        self.assertIn("Add --force to remove it", output)
        self.assertTrue(cached.is_file())
        self.assertFalse(release.exists())
        self.assertFalse((self.project / "data/.venv").exists())
        status, output = self.invoke("--full", "--dry-run")
        self.assertIn("Would ask before removing", output)
        for answer, kept in (("n", True), ("y", False)):
            with self.subTest(answer=answer), patch("sys.stdin.isatty", return_value=True), \
                    patch("builtins.input", return_value=answer) as asked:
                self.assertEqual(self.invoke("--full")[0], 0)
            self.assertIn("cannot download its installers again", asked.call_args.args[0])
            self.assertEqual(cached.is_file(), kept)

    # Runtime downloads are disposable, but any archive keeps the cache protected.
    def test_full_removes_the_cached_runtime_downloads_with_the_installers(self):
        # The executable build's checked downloads are archives, but no backups.
        runtime = self.put(self.project / "data/install-cache/python/cpython-3.13.18-install_only_stripped.tar.gz")
        with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", return_value="y"):
            status, output = self.invoke("--full")
        self.assertEqual(status, 0, output)
        self.assertNotIn("Keep", output)
        self.assertFalse(runtime.exists())
        # Another archive in the cache still protects it.
        backup = self.put(self.project / "data/install-cache/deb/saved_local-ai-ferry.tar.gz")
        with patch("sys.stdin.isatty", return_value=True), patch("builtins.input", return_value="y"):
            status, output = self.invoke("--full")
        self.assertIn("Keep", output)
        self.assertTrue(backup.exists())

    # Negated ignore rules keep intentionally tracked build files.
    def test_full_keeps_unignored_files_in_build_directory(self):
        self.put(self.project / "python-package/.gitignore", b"!/build/\n!/build/notes.txt\n")
        notes = self.put(self.project / "python-package/build/notes.txt")
        status, output = self.invoke("--full")
        self.assertEqual(status, 0, output)
        self.assertIn(f"Keep {notes.parent}", output)
        self.assertEqual(notes.read_bytes(), b"fixture")

    # The settings folder is kept whole, so an invalid config never makes cleanup remove a former secret path.
    def test_full_keeps_credentials_whatever_the_configuration_says(self):
        key = self.put(self.project / "config/secrets/terminal-server.secret", b"k" * 32)
        cache = self.put(self.project / "data/install-cache/private", b"c" * 16)
        self.put(self.project / "config/luntu.ini",
                 b"[open_terminal]\nsecret_file = data/install-cache/private\n[openwebui]\nport = invalid\n")
        status, output = self.invoke("--full", "--dry-run")
        self.assertEqual(status, 0, output)
        self.assertTrue(key.is_file())
        self.assertEqual(cache.read_bytes(), b"c" * 16)
        status, output = self.invoke("--full", "--force")
        self.assertEqual(status, 0, output)
        self.assertEqual(key.read_bytes(), b"k" * 32)
        self.assertFalse(cache.exists())

    # An active project or runtime lock blocks cleanup until the holder exits.
    def test_busy_project_or_runtime_prevents_cleanup(self):
        candidate = self.put(self.project / ".loaf-restore-active/images.tar")
        for lock in (
            locks.project_lock(self.project),
            locks.runtime_cleanup_lock(self.home),
        ):
            with lock:
                status, output = self.invoke()
            self.assertEqual(status, 1)
            self.assertIn("Wait for it to finish.", output)
            self.assertTrue(candidate.is_file())
            self.assertTrue(self.runtime.is_dir())

    # A symlinked runtime is refused rather than deleting its target.
    def test_cleanup_never_follows_runtime_symlinks(self):
        shutil.rmtree(self.runtime)
        other = self.put(self.home / "user-data/important")
        self.runtime.symlink_to(other.parent, target_is_directory=True)
        status, output = self.invoke("--full")
        self.assertEqual(status, 1)
        self.assertIn("local loaf runtime cache", output)
        self.assertTrue(other.is_file())

    # Paths reached through a symlinked parent are left untouched.
    def test_full_does_not_remove_paths_under_a_symlinked_parent(self):
        package = self.project / "python-package"
        destination = self.home / "alternate-source"
        package.rename(destination)
        package.symlink_to(destination, target_is_directory=True)
        build = self.put(destination / "build/keep")
        self.assertEqual(self.invoke("--full")[0], 0)
        self.assertTrue(build.is_file())

    # An empty ancestor .git marker does not turn a standalone install into a checkout.
    def test_standalone_ignores_an_empty_git_placeholder_in_an_ancestor(self):
        shutil.rmtree(self.project / ".git")
        (self.project.parent / ".git").mkdir()
        self.assertEqual(self.invoke("--full")[0], 0)
        self.assertTrue((self.project.parent / ".git").is_dir())
        self.assertFalse(self.runtime.exists())

    # The project lock refuses symlinks and hard links to external files.
    def test_project_lock_rejects_links_without_writing_targets(self):
        target = self.put(self.home / "elsewhere", b"")
        lock = self.project / "data" / locks.PROJECT_LOCK
        lock.parent.mkdir(exist_ok=True)
        for make_link in (lambda: lock.symlink_to(target), lambda: os.link(target, lock)):
            make_link()
            with self.assertRaisesRegex(OSError, "Lock file must be a regular file"), locks.project_lock(self.project):
                self.fail("Lock followed a link")
            self.assertEqual(target.read_bytes(), b"")
            lock.unlink()

    # A backup bundle under the runtime is protected user data, not a cache.
    def test_bundle_layout_cannot_be_cleaned_as_a_cache(self):
        bundle = self.runtime / f"20261123-1500_{transfer.BUNDLE_NAME}"
        archive = self.put(bundle / "custom.tar.gz")
        self.put(bundle / transfer.CHECKSUMS)
        self.put(bundle / transfer.LAUNCHER)
        status, output = self.invoke("--full")
        self.assertEqual(status, 0)
        self.assertIn("protected Git work, export, credentials or mount", output)
        self.assertTrue(archive.is_file())
