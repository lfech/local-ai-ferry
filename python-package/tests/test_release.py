"""Exercise release tagging with temporary Git repositories."""

from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests import ROOT, git_fixture_environment


@unittest.skipUnless(sys.version_info >= (3, 11), "The release helper requires Python 3.11 or newer.")
class ReleaseTests(unittest.TestCase):
    tag = "v1.2.3"
    ref = f"refs/tags/{tag}"

    # Create a temporary repository with the release helper and a committed version.
    def setUp(self):
        if not shutil.which("git"):
            self.skipTest("Git is required for release tests.")
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temporary)
        self.project = self.root / "project"
        (self.project / "scripts").mkdir(parents=True)
        self.script = self.project / "scripts/release.py"
        shutil.copyfile(ROOT / "scripts/release.py", self.script)
        self.env = git_fixture_environment()
        self.metadata = self.project / "python-package/pyproject.toml"
        self.metadata.parent.mkdir()
        self.write_version("1.2.3")
        self.git("init", "--quiet", "--initial-branch=main")
        self.git("config", "user.name", "Release Test")
        self.git("config", "user.email", "release@example.invalid")
        self.git("add", "--all")
        self.git("commit", "--quiet", "-m", "Prepare release")

    # Set the project version that the helper reads.
    def write_version(self, version):
        self.metadata.write_text(f'[project]\nversion = "{version}"\n', encoding="utf-8")

    # Run Git in the fixture repository with the hermetic environment.
    def git(self, *args, cwd=None):
        return subprocess.check_output(["git", *args], cwd=cwd or self.project, text=True, env=self.env).strip()

    # Invoke the release helper and optionally assert its exit status.
    def release(self, *args, success=True):
        result = subprocess.run(
            [sys.executable, str(self.script), *args], cwd=self.root, env=self.env, capture_output=True, text=True,
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
        return result

    # Register a remote, optionally creating its bare repository.
    def remote(self, name, *, create=True):
        path = self.root / f"{name}.git"
        if create:
            self.git("init", "--quiet", "--bare", str(path))
        self.git("remote", "add", name, str(path))
        return path

    # A dry run reports intended actions without creating tags or remotes.
    def test_dry_run_reports_commit_and_remotes_without_creating_refs(self):
        origin = self.remote("origin", create=False)
        mirror = self.remote("mirror", create=False)

        result = self.release("--dry-run", "origin", "mirror")

        self.assertIn(f"Would create annotated tag {self.tag} at {self.git('rev-parse', 'HEAD')[:12]}", result.stdout)
        self.assertIn(f"Would push {self.tag} to origin", result.stdout)
        self.assertIn(f"Would push {self.tag} to mirror", result.stdout)
        self.assertEqual(self.git("tag", "--list"), "")
        self.assertFalse(origin.exists())
        self.assertFalse(mirror.exists())

    # A notes file becomes the annotated tag message; no push happens.
    def test_creates_local_tag_from_a_notes_file(self):
        origin = self.remote("origin")
        notes = "## Release summary\n\n- A change"
        (self.root / "notes.md").write_text(notes + "\n", encoding="utf-8")

        self.release("-F", "notes.md")

        self.assertEqual(self.git("cat-file", "-t", self.ref), "tag")
        self.assertEqual(self.git("rev-parse", f"{self.ref}^{{}}"), self.git("rev-parse", "HEAD"))
        self.assertEqual(self.git("for-each-ref", "--format=%(contents)", self.ref), notes)
        self.assertEqual(self.git("for-each-ref", cwd=origin), "")

    # Generated tags verify when signing is configured; skip without GnuPG.
    def test_signs_and_verifies_a_release_tag_with_a_smoke_key(self):
        gpg = shutil.which("gpg")
        gpgconf = shutil.which("gpgconf")
        if gpg is None or gpgconf is None:
            self.skipTest("GnuPG is required for the signed release smoke test.")
        keyring = self.root / "gnupg"
        keyring.mkdir(mode=0o700)
        self.env["GNUPGHOME"] = str(keyring)
        agent = [gpgconf, "--homedir", str(keyring)]
        self.addCleanup(subprocess.run, [*agent, "--kill", "gpg-agent"], env=self.env,
                        capture_output=True, check=False, timeout=15)
        probe = subprocess.run([*agent, "--launch", "gpg-agent"], env=self.env,
                               capture_output=True, check=False, timeout=15)
        if probe.returncode:
            self.skipTest("GnuPG could not start an agent for the temporary test keyring.")

        email = "loaf-smoke@example.invalid"
        result = subprocess.run(
            [gpg, "--batch", "--no-tty", "--pinentry-mode", "loopback", "--passphrase", "",
             "--quick-generate-key", f"Loaf Release Smoke <{email}>", "ed25519", "sign", "1d"],
            env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.git("config", "gpg.program", gpg)
        self.git("config", "user.signingkey", email)
        self.git("config", "tag.gpgsign", "true")
        notes = "# Smoke release\n\nA summary.\n\n- A change"
        self.release("-m", notes)
        verification = subprocess.run(
            ["git", "verify-tag", self.tag], cwd=self.project, env=self.env,
            capture_output=True, text=True, check=False, timeout=15,
        )
        self.assertEqual(verification.returncode, 0, verification.stdout + verification.stderr)
        # Both release jobs take the notes from the tag without its signature.
        for path in (".github/workflows/release.yml", "scripts/gitea-release.py"):
            with self.subTest(path=path):
                formats = re.findall(r"--format=[\"']?(%[^\"']+)[\"']", (ROOT / path).read_text(encoding="utf-8"))
                self.assertEqual([self.git("for-each-ref", f"--format={form}", self.ref) for form in formats], [notes])

    # A failed push is retried with the same tag and no unrelated refs.
    def test_retries_a_failed_push_with_the_same_tag_and_no_other_refs(self):
        origin = self.remote("origin")
        mirror = self.remote("mirror", create=False)
        self.git("config", "push.followTags", "true")
        self.git("tag", "-a", "other", "-m", "Unrelated tag")
        self.release("-m", "Original notes", "origin", "mirror", success=False)
        tag_object = self.git("rev-parse", self.ref)
        self.assertEqual(self.git("rev-parse", self.ref, cwd=origin), tag_object)

        self.git("init", "--quiet", "--bare", str(mirror))
        result = self.release("origin", "mirror")
        self.assertIn("with its original notes", result.stdout)
        for remote in (origin, mirror):
            self.assertEqual(self.git("for-each-ref", "--format=%(refname) %(objectname)", cwd=remote),
                             f"{self.ref} {tag_object}")

    # Version changes in the working tree or index must be committed first.
    def test_rejects_an_uncommitted_version_change(self):
        self.write_version("1.2.4")
        with self.subTest("Working tree"):
            result = self.release("-m", "New version", success=False)
            self.assertIn("Commit the version change", result.stderr)
            self.assertEqual(self.git("tag", "--list"), "")
        with self.subTest("Index"):
            self.git("add", "--", "python-package/pyproject.toml")
            self.write_version("1.2.3")
            result = self.release("-m", "New version", success=False)
            self.assertIn("Commit the version change", result.stderr)
            self.assertEqual(self.git("tag", "--list"), "")

    # Every remote name is validated before any tag is created.
    def test_validates_all_remote_names_before_tagging(self):
        origin = self.remote("origin")
        self.release("-m", "New version", "origin", "missing", success=False)
        self.assertEqual(self.git("tag", "--list"), "")
        self.assertEqual(self.git("for-each-ref", cwd=origin), "")

    # An existing tag for another commit is never replaced.
    def test_refuses_to_replace_a_tag_for_another_commit(self):
        self.git("tag", "-a", self.tag, "-m", "Earlier release")
        previous = self.git("rev-parse", self.ref)
        self.git("commit", "--quiet", "--allow-empty", "-m", "A newer commit")
        result = self.release("-m", "New release", success=False)
        self.assertIn("Use a new release version", result.stderr)
        self.assertEqual(self.git("rev-parse", self.ref), previous)

    # A lightweight tag cannot be reused as an annotated release tag.
    def test_refuses_to_reuse_a_lightweight_tag(self):
        self.git("tag", self.tag)
        result = self.release("-m", "New release", success=False)
        self.assertIn("already exists as a lightweight tag", result.stderr)
        self.assertEqual(self.git("cat-file", "-t", self.ref), "commit")
