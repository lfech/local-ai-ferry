# tests/test_pins.py - The image pins of the settings database against the shipped ones (CFG-1, GEN-6).
"""A database filled by an earlier release keeps that release's pins. loaf offers the new ones, tells the administrator's
own pins and the kept ones apart through two facts, and refuses a worker build whose base Python does not fit the packaged
hash locks. Pure functions over the packaged seed; no Docker."""

from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from loaf import config, pins, services, store

SHIPPED = pins.shipped_texts(False)
OLD_SWIFT = {"images.swift_image": "python:3.12-slim-bookworm", "images.swift_image_hash": "1a" * 32}


def settings_of(texts):
    return config.Settings(**{name.removeprefix("images."): value for name, value in texts.items()
                              if name.startswith("images.")})


class PinModelTests(unittest.TestCase):
    def states(self, stored, facts=None):
        return {entry["field"]: entry["state"] for entry in pins.report({**SHIPPED, **stored}, SHIPPED, facts or {})}

    def test_groups_cover_every_pinned_setting_once(self):
        fields = [name for pin in pins.PINS for name in pin.settings]
        self.assertEqual(len(fields), len(set(fields)))
        self.assertIn("images.vllm_image_hash", fields)
        self.assertEqual(pins.PIN["vllm_image"].image, "swift")
        self.assertEqual(pins.PIN["docling_version"].label, "Docling")
        self.assertIsNone(pins.PIN["mcpo_version"].hash)
        # Every pin setting is one that Configuration leaves to the Images page.
        from loaf import controls
        self.assertEqual(set(fields), controls.ELSEWHERE - {"online.enabled"})

    def test_a_fresh_database_offers_nothing(self):
        self.assertEqual(pins.report(dict(SHIPPED), SHIPPED, {}), [])

    def test_an_older_default_without_facts_is_offered(self):
        entries = pins.report({**SHIPPED, **OLD_SWIFT}, SHIPPED, {})
        self.assertEqual(entries, [{"image": "swift", "name": "MS-SWIFT worker", "field": "swift_image", "label": "base",
                                    "current": "python:3.12-slim-bookworm@sha256:" + "1a" * 32,
                                    "shipped": f"{SHIPPED['images.swift_image']}@sha256:{SHIPPED['images.swift_image_hash']}",
                                    "state": "offered"}])
        self.assertEqual(pins.offered(entries), entries)

    def test_a_chosen_key_is_own(self):
        self.assertEqual(self.states(OLD_SWIFT, {pins.CHOSEN: json.dumps(["swift_image"])}), {"swift_image": "own"})

    def test_a_kept_value_stays_until_another_release_ships_another_one(self):
        shipped = pins.value(pins.PIN["swift_image"], SHIPPED)
        self.assertEqual(self.states(OLD_SWIFT, {pins.DECLINED: json.dumps({"swift_image": shipped})}),
                         {"swift_image": "kept"})
        older = json.dumps({"swift_image": "python:3.13-slim-trixie@sha256:" + "2b" * 32})
        self.assertEqual(self.states(OLD_SWIFT, {pins.DECLINED: older}), {"swift_image": "offered"})

    def test_the_same_tag_with_another_digest_is_one_offered_group(self):
        stored = {"images.webui_image_hash": "ef" * 32}
        self.assertEqual(self.states(stored), {"webui_image": "offered"})
        changes = pins.adopt_changes(pins.report({**SHIPPED, **stored}, SHIPPED, {}), SHIPPED)
        self.assertEqual(changes, {"images.webui_image": SHIPPED["images.webui_image"],
                                   "images.webui_image_hash": SHIPPED["images.webui_image_hash"]})

    def test_a_release_is_offered(self):
        entries = pins.report({**SHIPPED, "images.docling_version": "2.150.0"}, SHIPPED, {})
        self.assertEqual([(entry["image"], entry["label"], entry["current"], entry["state"]) for entry in entries],
                         [("dataprep", "Docling", "2.150.0", "offered")])
        self.assertEqual(pins.adopt_changes(entries, SHIPPED),
                         {"images.docling_version": SHIPPED["images.docling_version"]})

    def test_unparsable_facts_count_as_empty(self):
        self.assertEqual(self.states(OLD_SWIFT, {pins.CHOSEN: "{not json", pins.DECLINED: "[1]"}),
                         {"swift_image": "offered"})

    def test_note_adds_and_removes_and_keep_writes_the_shipped_values(self):
        self.assertEqual(pins.note({}, {"openwebui.port": "3000"}, SHIPPED), {})
        chosen = pins.note({pins.DECLINED: json.dumps({"swift_image": "x"})}, OLD_SWIFT, SHIPPED)
        self.assertEqual(json.loads(chosen[pins.CHOSEN]), ["swift_image"])
        self.assertEqual(json.loads(chosen[pins.DECLINED]), {})
        back = pins.note(chosen, {name: SHIPPED[name] for name in OLD_SWIFT}, SHIPPED)
        self.assertEqual((json.loads(back[pins.CHOSEN]), json.loads(back[pins.DECLINED])), ([], {}))

        entries = pins.report({**SHIPPED, **OLD_SWIFT, "images.gitleaks_version": "8.0.0"}, SHIPPED, {})
        kept = json.loads(pins.keep({}, entries)[pins.DECLINED])
        self.assertEqual(kept, {"swift_image": pins.value(pins.PIN["swift_image"], SHIPPED),
                                "gitleaks_version": SHIPPED["images.gitleaks_version"]})
        self.assertEqual(self.states({**OLD_SWIFT, "images.gitleaks_version": "8.0.0"}, pins.keep({}, entries)),
                         {"swift_image": "kept", "gitleaks_version": "kept"})

    def test_the_database_probe_reads_the_facts_without_creating_a_database(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "loaf.db"
            self.assertIsNone(store.probe(path))
            self.assertFalse(path.exists())
            with closing(store.Store(path)) as database:
                database.save({"images.swift_image": "python:3.12"})
                database.set_facts({pins.CHOSEN: "[]", "other": "x"})
                expected = {"settings": {"images.swift_image": "python:3.12"}, "facts": {pins.CHOSEN: "[]"}}
                self.assertEqual(database.probe(), expected)
            self.assertEqual(store.probe(path), expected)


class PythonPrecheckTests(unittest.TestCase):
    def problem(self, image, **texts):
        stored = {**SHIPPED, **{f"images.{name}": value for name, value in texts.items()}}
        return pins.python_problem(services.IMAGE[image], settings_of(stored), SHIPPED)

    def test_an_older_worker_base_refuses_by_name(self):
        for mode in ("cpu", "cuda-slim"):
            with self.subTest(mode=mode):
                text, strict = self.problem("swift", swift_image="python:3.12", swift_mode=mode) or ("", False)
                self.assertTrue(strict)
                self.assertIn("[images] swift_image", text)
                self.assertIn("CPython 3.14", text)
                self.assertIn("Use the version loaf ships", text)

    def test_unchecked_bases_give_none(self):
        self.assertIsNone(self.problem("swift", swift_image="python:3.12", swift_mode="cuda"))
        self.assertIsNone(self.problem("swift", swift_image="example.org/python:3.12", swift_mode="cpu"))
        self.assertIsNone(self.problem("swift", swift_image="python:3", swift_mode="cpu"))
        self.assertIsNone(self.problem("swift", swift_image="docker.io/library/python:3.14-slim", swift_mode="cpu"))
        self.assertIsNone(self.problem("webui"))

    def test_document_preparation_only_warns_and_only_with_shipped_releases(self):
        text, strict = self.problem("dataprep", dataprep_image="python:3.12-slim") or ("", True)
        self.assertFalse(strict)
        self.assertIn("[images] dataprep_image", text)
        self.assertIsNone(self.problem("dataprep", dataprep_image="python:3.12-slim", docling_version="2.150.0"))


if __name__ == "__main__":
    unittest.main()
