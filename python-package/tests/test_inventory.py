"""Check the component inventory behind the release SBOM and the vulnerability scan."""

import importlib.util
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tests import ROOT

spec = importlib.util.spec_from_file_location("loaf_inventory_test", ROOT / "scripts/inventory.py")
inventory = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inventory)

DIGEST = "a" * 64
DATA = "python-package/src/loaf/data"


class InventoryTests(unittest.TestCase):
    # A small tree with one file of every kind that the inventory reads.
    def setUp(self):
        folder = tempfile.TemporaryDirectory()  # enterContext needs Python 3.11
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        files = {
            "python-package/pyproject.toml": '[project]\nname = "local-ai-ferry"\nversion = "1.2.3"\n',
            f"{DATA}/docker/app/requirements.txt": (
                "# uv pip compile --generate-hashes\n"
                "Typing_Extensions==4.16.0 ; python_full_version < '3.13' \\\n"
                f"    --hash=sha256:{DIGEST}\n"
                "torch[cpu]==2.14.0+cpu \\\n"
                f"    --hash=sha256:{DIGEST}\n"),
            f"{DATA}/docker/app/tool.lock": f"gitleaks 8.30.1 sha256:{DIGEST}\n",
            f"{DATA}/docker/app/Dockerfile": (
                f"ARG BASE_IMAGE=ghcr.io/org/base:1.0-slim@sha256:{DIGEST}\n"
                f"FROM python:3.12-slim@sha256:{'b' * 64} AS build\nFROM ${{BASE_IMAGE}}\n"),
            f"{DATA}/docker/web/package-lock.json": json.dumps({"lockfileVersion": 3, "packages": {
                "": {"name": "web", "version": "0.0.0"},
                "node_modules/@scope/kit": {"version": "2.0.0", "dev": True,
                                            "integrity": "sha512-" + "A" * 86 + "=="},
                "node_modules/linked": {"link": True, "resolved": "../linked"},
            }}),
            f"{DATA}/docker/web/node_modules/dep/requirements.txt": "unpinned>=1\n",
            f"{DATA}/config/luntu.ini": (
                f"[images]\nollama_image = ollama/ollama:0.40.26\nollama_image_hash = {'c' * 64}\n"
                f"# webui_image = ghcr.io/open-webui/open-webui:v1\n# webui_image_hash = {'d' * 64}\n"
                "dataprep_image = python:3.12-slim\ndataprep_image_hash =\n"),
            "showcase/demo/requirements.txt": "playwright==1.66.1\n",
        }
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text, encoding="utf-8")

    def components(self, **arguments):
        return {component["purl"]: component for component in inventory.sbom(self.root, **arguments)["components"]}

    # Every lock file kind becomes components with package URLs; node_modules and unpinned settings stay out.
    def test_sbom_lists_the_pinned_components(self):
        bom = inventory.sbom(self.root, python="3.13.18")
        self.assertEqual((bom["bomFormat"], bom["specVersion"]), ("CycloneDX", "1.6"))
        self.assertEqual(bom["metadata"]["component"]["purl"], "pkg:pypi/local-ai-ferry@1.2.3")
        components = {component["purl"]: component for component in bom["components"]}
        self.assertEqual(sorted(components), sorted([
            "pkg:generic/cpython@3.13.18",
            "pkg:golang/github.com/zricethezav/gitleaks/v8@v8.30.1",
            "pkg:npm/%40scope/kit@2.0.0",
            f"pkg:oci/base@sha256%3A{DIGEST}?repository_url=ghcr.io/org/base&tag=1.0-slim",
            f"pkg:oci/ollama@sha256%3A{'c' * 64}?repository_url=docker.io/ollama/ollama&tag=0.40.26",
            f"pkg:oci/python@sha256%3A{'b' * 64}?repository_url=docker.io/library/python&tag=3.12-slim",
            "pkg:pypi/playwright@1.66.1",
            "pkg:pypi/torch@2.14.0%2Bcpu",
            "pkg:pypi/typing-extensions@4.16.0",
        ]))
        kit = components["pkg:npm/%40scope/kit@2.0.0"]
        self.assertEqual((kit["scope"], kit["hashes"][0]["alg"], len(kit["hashes"][0]["content"])),
                         ("excluded", "SHA-512", 128))
        self.assertEqual(components["pkg:pypi/playwright@1.66.1"]["properties"],
                         [{"name": "loaf:source", "value": "showcase/demo/requirements.txt"}])
        self.assertEqual(components["pkg:generic/cpython@3.13.18"]["cpe"],
                         "cpe:2.3:a:python:python:3.13.18:*:*:*:*:*:*:*")

    # A component pinned in several files is listed once with every source.
    def test_shared_component_lists_each_source(self):
        (self.root / DATA / "docker/other").mkdir()
        (self.root / DATA / "docker/other/requirements.txt").write_text("typing-extensions==4.16.0\n")
        sources = self.components()["pkg:pypi/typing-extensions@4.16.0"]["properties"]
        self.assertEqual([entry["value"] for entry in sources],
                         [f"{DATA}/docker/app/requirements.txt", f"{DATA}/docker/other/requirements.txt"])

    # The same tree and SOURCE_DATE_EPOCH give the same document.
    def test_sbom_is_reproducible(self):
        with patch.dict(os.environ, {"SOURCE_DATE_EPOCH": "1700000000"}):
            first, second = inventory.sbom(self.root), inventory.sbom(self.root)
        self.assertEqual(first, second)
        self.assertEqual(first["metadata"]["timestamp"], "2023-11-14T22:13:20Z")
        self.assertTrue(first["serialNumber"].startswith("urn:uuid:"))

    # An unpinned requirement or a malformed lock is refused, and no output file is written.
    def test_unpinned_requirement_and_bad_lock_are_refused(self):
        output = self.root / "sbom.json"
        for name, text, message in (
            (f"{DATA}/docker/app/requirements.txt", "requests>=2\n", "pin the requirement with =="),
            (f"{DATA}/docker/app/tool.lock", "gitleaks 8.30.1\n", "expected NAME VERSION sha256:DIGEST"),
        ):
            with self.subTest(name=name):
                original = (self.root / name).read_text()
                self.addCleanup((self.root / name).write_text, original)
                (self.root / name).write_text(text)
                with self.assertRaisesRegex(ValueError, message):
                    inventory.sbom(self.root)
                stderr = io.StringIO()
                with patch.object(inventory, "ROOT", self.root), redirect_stderr(stderr):
                    self.assertEqual(inventory.main(["sbom", "--output", str(output)]), 1)
                self.assertIn(message, stderr.getvalue())
                self.assertFalse(output.exists())
                (self.root / name).write_text(original)

    # The image list keeps one entry per pinned image and skips settings without a digest.
    def test_images_command(self):
        stdout = io.StringIO()
        with patch.object(inventory, "ROOT", self.root), redirect_stdout(stdout):
            self.assertEqual(inventory.main(["images"]), 0)
        self.assertEqual(stdout.getvalue().splitlines(), [
            f"ghcr.io/org/base:1.0-slim@sha256:{DIGEST}",
            f"ollama/ollama:0.40.26@sha256:{'c' * 64}",
            f"python:3.12-slim@sha256:{'b' * 64}",
        ])


class RepositoryInventoryTests(unittest.TestCase):
    # Every committed lock file of the repository parses, and the shipped bases are listed.
    def test_repository_tree(self):
        files = {path.as_posix() for path in inventory.lock_files(ROOT)}
        for name in (f"{DATA}/docker/luntu/web/package-lock.json", f"{DATA}/docker/luntu/requirements.txt",
                     f"{DATA}/docker/dataprep/gitleaks.lock", "python-package/tests/requirements.txt"):
            self.assertIn(name, files)
        bom = inventory.sbom(ROOT)
        kinds = {component["purl"].split("/", 1)[0] for component in bom["components"]}
        self.assertEqual(kinds, {"pkg:pypi", "pkg:npm", "pkg:golang", "pkg:oci"})
        images = {image for image, _, _ in inventory.images(ROOT)}
        self.assertTrue(any(image.startswith("ollama/ollama:") for image in images))

    # The release builds, uploads and attests the SBOM with the other assets.
    def test_release_publishes_the_sbom(self):
        for path in ("scripts/build-release.sh", "scripts/gitea-release.py", ".github/workflows/release.yml"):
            with self.subTest(path=path):
                self.assertIn("loaf-sbom.cdx.json", (ROOT / path).read_text(encoding="utf-8"))
        build = (ROOT / "scripts/build-release.sh").read_text(encoding="utf-8")
        self.assertIn("loaf-signing-key.pem loaf-sbom.cdx.json > SHA256SUMS", build)


if __name__ == "__main__":
    unittest.main()
