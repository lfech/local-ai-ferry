# test_catalog.py - Opt-in checks that the pinned example models exist at Hugging Face.
# The checks read repository listings only; they never download model weights.
# Set RUN_CATALOG_TESTS=1 before discovery; default tests perform no network I/O.
"""Small optional Hugging Face listing requests for every shipped model list."""
from concurrent.futures import ThreadPoolExecutor
import os
import unittest

from loaf import models
from tests import ROOT, TESTS_DIR


# --- Pinned commits of the public example lists ---
@unittest.skipUnless(os.environ.get('RUN_CATALOG_TESTS') == '1', 'Set RUN_CATALOG_TESTS=1 for public Hugging Face listing checks.')
class CatalogTests(unittest.TestCase):
    # Every pinned chat model has exactly one GGUF file with an LFS checksum, and every research model its weights.
    def test_every_example_resolves_to_pinned_files(self):
        paths = [
            *sorted((TESTS_DIR / 'fixtures/defaults').glob('model*.ini')),
            *sorted((ROOT / 'docs/examples/models').glob('*.ini')),
        ]
        entries = [entry for path in paths for entries in vars(models.read(path)).values() for entry in entries]
        # dict preserves first occurrence, so a shared model gets one request.
        repositories = dict.fromkeys((entry.repository, entry.revision) for entry in entries if entry.repository)
        with ThreadPoolExecutor(max_workers=4) as workers:
            listings = {key: workers.submit(models.repository_files, *key) for key in repositories}
            for entry in entries:
                with self.subTest(model=entry.source, revision=entry.revision):
                    files = listings[(entry.repository, entry.revision)].result()
                    if isinstance(entry, models.ChatModel):
                        name = models.gguf_file(list(files), entry.quantization)
                        self.assertTrue(files[name].sha256)
                    else:
                        research = [name for name in files if models.research_member(name)]
                        models.check_research_files(entry, research)
