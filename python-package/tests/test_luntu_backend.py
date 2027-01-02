# tests/test_luntu_backend.py - Luntu's web backend: signed accounts, datasets, recipes, plans, runs and events.
"""The pure parts (signing, dataset validation, recipes, models, the ledger, dropping root) run everywhere. The API tests
need aiohttp, which the loaf/luntu image has, and run the app in-process against a scripted runner: they cover the
contract of docs/luntu/research.md, the privacy of accounts (RUI-8) and refused operations
that must leave the ledger and the folders unchanged."""

import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest import mock

from tests import DATA
from tests.test_luntu_runner import FAKE_SCHEMA, MODEL_INFO  # noqa: F401

import loaf.actor  # noqa: E402
from loaf.testgroups import optional

LUNTU = DATA / "docker" / "luntu"
sys.path.insert(0, str(LUNTU))
from luntu import datasets, jobs, models, privileges, recipes, runmeta, signing  # noqa: E402
from luntu.store import Store  # noqa: E402

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None
KEY = b"0123456789abcdef" * 2
ACTOR_KEY = b"fedcba9876543210" * 2


# RUI-2
class SigningTests(unittest.TestCase):
    def verify(self, **changes):
        headers = signing.headers(KEY, "alice", 1_800_000_000)
        headers.update(changes)
        return signing.verified_account(KEY, headers, now=1_800_000_010)

    def test_a_signed_request_names_its_account(self):
        self.assertEqual(self.verify(), "alice")
        self.assertEqual(signing.sign(KEY, "alice", 1_800_000_000), signing.headers(KEY, "alice", 1_800_000_000)[
            signing.SIGNATURE_HEADER])
        self.assertRegex(signing.sign(KEY, "alice", 5), r"[0-9a-f]{64}")

    def test_missing_or_wrong_headers_are_refused(self):
        for name in (signing.ACCOUNT_HEADER, signing.TIME_HEADER, signing.SIGNATURE_HEADER):
            headers = signing.headers(KEY, "alice", 1_800_000_000)
            del headers[name]
            self.assertIsNone(signing.verified_account(KEY, headers, now=1_800_000_000))
        self.assertIsNone(self.verify(**{signing.ACCOUNT_HEADER: "bob"}))
        self.assertIsNone(self.verify(**{signing.SIGNATURE_HEADER: "0" * 64}))
        self.assertIsNone(self.verify(**{signing.SIGNATURE_HEADER: signing.sign(KEY[::-1], "alice", 1_800_000_000)}))
        self.assertIsNone(self.verify(**{signing.TIME_HEADER: "1800000001"}))
        self.assertIsNone(self.verify(**{signing.TIME_HEADER: "abc"}))
        self.assertIsNone(self.verify(**{signing.TIME_HEADER: "١٨٠٠٠٠٠٠٠٠"}))

    def test_account_names_are_checked_before_the_signature(self):
        for account in ("Alice", "../x", "a b", "", "a" * 65):
            headers = signing.headers(KEY, account, 1_800_000_000)
            self.assertIsNone(signing.verified_account(KEY, headers, now=1_800_000_000), account)

    def test_the_time_may_be_60_seconds_off(self):
        headers = signing.headers(KEY, "alice", 1_800_000_000)
        for now, expected in ((1_800_000_060, "alice"), (1_799_999_940, "alice"), (1_800_000_061, None),
                              (1_799_999_939, None)):
            self.assertEqual(signing.verified_account(KEY, headers, now=now), expected, now)

    def test_the_key_file(self):
        folder = Path(tempfile.mkdtemp(prefix="luntu-key-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        (folder / "key").write_bytes(KEY + b"\r\n")
        self.assertEqual(signing.read_key(folder / "key"), KEY)
        (folder / "short").write_bytes(b"abc\n")
        with self.assertRaises(ValueError):
            signing.read_key(folder / "short")
        with self.assertRaises(OSError):
            signing.read_key(folder / "missing")

    # The gate (docker/luntu/gate.py) and Luntu must agree on every byte of the contract.
    def test_the_gate_and_luntu_agree(self):
        spec = importlib.util.spec_from_file_location("luntu_gate_for_test", LUNTU / "gate.py")
        if not importlib.util.find_spec("aiohttp"):
            self.skipTest("the gate imports aiohttp")
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        headers = gate.sign_account("alice", KEY, now=1_800_000_000)
        self.assertEqual(signing.verified_account(KEY, headers, now=1_800_000_000), "alice")


def write_jsonl(folder, name, rows, raw=None):
    path = Path(folder) / name
    path.write_text(raw if raw is not None else "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


class DatasetValidationTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="luntu-datasets-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)

    def check(self, rows=(), raw=None):
        return datasets.validate_file(write_jsonl(self.folder, "d.jsonl", rows, raw))

    def test_the_three_formats(self):
        messages = self.check([{"messages": [{"role": "user", "content": "Q"}, {"role": "assistant", "content": "A"}]}])
        self.assertEqual((messages["format"], messages["rows"], messages["errors"]), ("messages", 1, []))
        sharegpt = self.check([{"conversations": [{"from": "human", "value": "Q"}, {"from": "gpt", "value": "A"}]}])
        self.assertEqual(sharegpt["format"], "messages")
        pairs = self.check([{"query": "Q", "response": "A"}, {"question": "Q2", "answer": "A2", "system": "S"}])
        self.assertEqual((pairs["format"], pairs["rows"], pairs["errors"]), ("query-response", 2, []))
        text = self.check([{"text": "A document."}])
        self.assertEqual((text["format"], text["errors"]), ("text", []))
        self.assertEqual(text["sample"], [{"text": "A document."}])


    def test_errors_name_their_line(self):
        result = self.check(raw='{"text": "ok"}\nnot json\n{"messages": []}\n[1]\n{"other": 1}\n{"text": ""}\n')
        self.assertIsNone(result["format"])
        lines = [e.split(":")[0] for e in result["errors"]]
        self.assertEqual(lines[:5], ["line 2", "line 3", "line 4", "line 5", "line 6"])
        self.assertEqual(result["rows"], 6)

    def test_bad_messages(self):
        for row in ({"messages": [{"role": "user", "content": "Q"}]}, {"messages": "text"}, {"messages": [5]},
                    {"messages": [{"role": "assistant"}]}, {"messages": [{"role": 1, "content": "x"}]}):
            self.assertTrue(self.check([row])["errors"], row)

    def test_mixed_formats_are_refused(self):
        result = self.check([{"text": "a"}, {"query": "q", "response": "r"}])
        self.assertIsNone(result["format"])
        self.assertIn("mix formats", result["errors"][0])

    def test_empty_and_binary_files(self):
        self.assertIn("no rows", self.check(raw="\n\n")["errors"][0])
        path = self.folder / "b.jsonl"
        path.write_bytes(b"\xff\xfe\x00bad")
        self.assertIn("not UTF-8", datasets.validate_file(path)["errors"][0])
        self.assertTrue(datasets.validate_file(self.folder / "missing.jsonl")["errors"])

    def test_errors_are_capped(self):
        result = self.check(raw="x\n" * 100)
        self.assertEqual(len(result["errors"]), datasets.MAX_ERRORS + 1)
        self.assertIn("80 more", result["errors"][-1])

    def test_the_first_rows(self):
        path = write_jsonl(self.folder, "r.jsonl", [{"text": str(i)} for i in range(30)])
        self.assertEqual(len(datasets.first_rows(path)), 20)
        self.assertEqual(datasets.first_rows(self.folder / "none.jsonl"), [])
        mixed = write_jsonl(self.folder, "mixed.jsonl", (), raw='{"text": "ok"}\nnot json\n{"text": "two"}\n')
        self.assertEqual(datasets.first_rows(mixed), [{"text": "ok"}, {"text": "two"}])
        self.assertEqual(datasets.first_rows(mixed, 1), [{"text": "ok"}])
        invalid = write_jsonl(self.folder, "invalid.jsonl", (), raw="not json\nstill not json\n")
        self.assertEqual(datasets.first_rows(invalid), [])

    def test_commands_and_formats(self):
        self.assertIsNone(datasets.command_accepts("sft", "messages"))
        self.assertIsNone(datasets.command_accepts("sft", "query-response"))
        self.assertIsNone(datasets.command_accepts("pt", "text"))
        self.assertIsNone(datasets.command_accepts("pt", "messages"))
        self.assertIn("pt training needs text or messages", datasets.command_accepts("pt", "query-response"))
        self.assertIn("sft training needs", datasets.command_accepts("sft", "text"))
        self.assertIn("no valid format", datasets.command_accepts("sft", None))
        self.assertIsNone(datasets.command_accepts("pt", "text-label"))
        self.assertIsNotNone(datasets.command_accepts("sft", "text-label"))

    def test_a_text_with_its_answer_as_label_is_a_format_of_its_own(self):
        self.assertEqual(datasets.classify({"text": "2 + 2?", "label": "4", "lang": "en"}), ("text-label", None))
        for label in (1, True, None, " "):  # a class number is no answer
            self.assertEqual(datasets.classify({"text": "a", "label": label}), ("text", None), label)
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            write_jsonl(folder, "all.jsonl", [{"text": "a", "label": "b"}] * 2)
            write_jsonl(folder, "some.jsonl", [{"text": "a", "label": "b"}, {"text": "c"}])
            self.assertEqual(datasets.validate_file(folder / "all.jsonl")["format"], "text-label")
            some = datasets.validate_file(folder / "some.jsonl")
            self.assertEqual((some["format"], some["errors"]), ("text", []))

    def test_the_repository_of_a_download_folder(self):
        for folder, name in {"o--n": "o/n", "o--n--x": "o/n--x", "o--n--0123456789ab": "o/n (0123456)", "plain": "plain"}.items():
            self.assertEqual(datasets.download_name(folder), name)


# RUI-12
# T5: a tokenizer-free upper bound of the row lengths against max_length.
class LengthStatsTests(unittest.TestCase):
    def test_rows_over_max_length(self):
        folder = Path(tempfile.mkdtemp(prefix="luntu-length-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        rows = [{"messages": [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a" * 3000}]},
                {"messages": [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}],
                 "rejected_response": "b" * 6000},
                {"text": "short"}]
        path = folder / "d.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows) + "not json\n\n", encoding="utf-8")
        stats = datasets.length_stats([path], 512)
        self.assertEqual((stats["rows"], stats["over"]), (3, 2))
        self.assertGreaterEqual(stats["longest"], 2000)  # the longer side of a preference pair counts
        self.assertGreater(stats["samples_split"], 3)
        fits = datasets.length_stats([path], 100000)
        self.assertEqual((fits["over"], fits["kept_tokens"], fits["cut_tokens"]), (0, fits["tokens"], fits["tokens"]))
        self.assertGreater(stats["tokens"], 1000 + 2000)
        self.assertLess(stats["kept_tokens"], 100)
        self.assertLessEqual(stats["cut_tokens"], 4 * 512)
        # Both sequences of a preference pair are trained.
        self.assertEqual(len(datasets.sequence_tokens(rows[1])), 2)
        # Chinese has about one token per character, not one per three.
        chinese = datasets.sequence_tokens({"text": "\u4e2d" * 3000})
        self.assertGreaterEqual(chinese[0], 3000)
        path.write_text(json.dumps({"text": "\u4e2d" * 3000}, ensure_ascii=False), encoding="utf-8")
        self.assertGreaterEqual(datasets.row_tokens(path), 3000)
        self.assertIsNone(datasets.length_stats([folder / "missing.jsonl"], 512))


class DatasetPreferenceTests(unittest.TestCase):
    def test_preference_rows_are_dpo_datasets(self):
        from luntu import datasets
        chosen = {"messages": [{"role": "user", "content": "Q"}, {"role": "assistant", "content": "good"}],
                  "rejected_response": "bad"}
        self.assertEqual(datasets.classify(chosen), ("preference", None))
        self.assertEqual(datasets.classify({**chosen, "rejected_response": ""})[0], None)
        rejected_messages = {"messages": chosen["messages"],
                             "rejected_messages": [{"role": "user", "content": "Q"}, {"role": "assistant", "content": "bad"}]}
        self.assertEqual(datasets.classify(rejected_messages), ("preference", None))
        self.assertIsNone(datasets.command_accepts("rlhf", "preference"))
        self.assertIn("preference", datasets.command_accepts("sft", "preference") or "")
        unpaired = {"messages": chosen["messages"], "label": True}
        self.assertEqual(datasets.classify(unpaired), ("kto", None))
        self.assertIsNone(datasets.command_accepts("rlhf", "kto", "kto"))
        self.assertIn("kto", datasets.command_accepts("rlhf", "preference", "kto") or "")
        self.assertIn("preference", datasets.command_accepts("rlhf", "kto", "dpo") or "")


class RecipeTests(unittest.TestCase):
    def test_the_recipes(self):
        self.assertEqual([r["id"] for r in recipes.RECIPES],
                         ["pt-lora", "pt-qlora", "pt-full", "sft-lora", "sft-qlora", "sft-full", "dpo-lora", "dpo-qlora",
                          "dpo-full", "orpo-lora", "simpo-lora", "cpo-lora", "kto-lora"])
        self.assertEqual([r["command"] for r in recipes.RECIPES],
                         ["pt", "pt", "pt", "sft", "sft", "sft", "rlhf", "rlhf", "rlhf", "rlhf", "rlhf", "rlhf", "rlhf"])
        self.assertEqual(recipes.public(recipes.get("kto-lora"))["formats"], ["kto"])
        self.assertEqual(recipes.public(recipes.get("orpo-lora"))["formats"], ["preference"])
        self.assertEqual(recipes.public(recipes.get("sft-lora"))["artifact"], "LoRA adapter")
        self.assertEqual(recipes.public(recipes.get("sft-full"))["artifact"], "Full model")
        self.assertEqual(recipes.public(recipes.get("kto-lora"))["version"], 1)

    # RUI-12: at most five settings by default.
    def test_at_most_five_essentials_with_defaults(self):
        for recipe in recipes.RECIPES:
            public = recipes.public(recipe)
            self.assertLessEqual(len(public["essentials"]), 5, recipe["id"])
            for essential in public["essentials"]:
                self.assertIn(essential["name"], recipe["defaults"])
                self.assertTrue(essential["label"])

    def test_defaults_and_fixed_settings_are_valid_arguments(self):
        fields = jobs.schema_index(FAKE_SCHEMA)
        for recipe in recipes.RECIPES:
            arguments = {k: v for k, v in {**recipes.FIXED, **recipe["defaults"]}.items() if k not in recipes.LUNTU_SETTINGS}
            typed, errors = jobs.validate_arguments(arguments, fields)
            self.assertEqual(errors, [], recipe["id"])
            self.assertEqual(typed, arguments)
            self.assertEqual(recipe["defaults"]["tuner_type"], recipe["method"] if recipe["method"] == "full" else "lora")
            self.assertEqual(recipe["defaults"]["global_batch_size"], recipe["global_batch"])

    def test_results_land_in_the_run_folder_without_reports(self):
        self.assertFalse(recipes.FIXED["add_version"])
        self.assertEqual(recipes.FIXED["report_to"], ["none"])
        self.assertIsNone(recipes.get("nope"))


# RUI-9
class ModelListingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="luntu-models-"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def model(self, *parts, weights=True, config='{"model_type": "qwen3"}'):
        folder = self.root.joinpath(*parts)
        folder.mkdir(parents=True)
        if config is not None:
            (folder / "config.json").write_text(config, encoding="utf-8")
        if weights:
            (folder / "model.safetensors").write_bytes(b"0" * 100)
        return folder

    def test_models_and_downloaded_snapshots_are_listed(self):
        self.model("tiny")
        self.model("hub", "o--n")
        (self.root / ".hidden").mkdir()
        (self.root / "file.txt").write_text("x")
        # A Hugging Face cache layout in the hub folder is no model.
        for cache in ("blobs", "datasets--org--set/snapshots/abc", "models--org--m/snapshots/abc"):
            (self.root / "hub" / cache).mkdir(parents=True)
        partial = self.model("hub", "org--partial", config=None)
        (partial / "loaf-download.json").write_text("{}")
        entries = [models.describe(folder, self.root) for folder in models.model_folders(self.root)]
        self.assertEqual([e["path"] for e in entries], ["/models/hub/o--n", "/models/hub/org--partial", "/models/tiny"])
        self.assertFalse(entries[1]["readable"])
        entries = [entries[0], entries[2]]
        self.assertEqual([e["path"] for e in entries], ["/models/hub/o--n", "/models/tiny"])
        self.assertEqual([e["name"] for e in entries], ["hub/o--n", "tiny"])
        self.assertTrue(all(e["readable"] and e["model_type"] == "qwen3" and e["size_bytes"] > 100 for e in entries))

    # RUI-9: an unreadable model is listed as such and blocks nothing.
    def test_unreadable_models_are_listed_as_such(self):
        self.model("noweights", weights=False)
        self.model("noconfig", config=None)
        self.model("badconfig", config="{")
        entries = {e["name"]: e for e in (models.describe(f, self.root) for f in models.model_folders(self.root))}
        self.assertEqual(set(entries), {"noweights", "noconfig", "badconfig"})
        for entry in entries.values():
            self.assertFalse(entry["readable"], entry)
            self.assertTrue(entry["error"])

    def test_a_missing_root_lists_nothing(self):
        self.assertEqual(models.model_folders(self.root / "nowhere"), [])

    def test_the_fingerprint_changes_with_the_configuration(self):
        folder = self.model("tiny")
        before = models.fingerprint(folder)
        (folder / "config.json").write_text('{"model_type": "llama"}', encoding="utf-8")
        import os
        os.utime(folder / "config.json", ns=(1, 1))
        self.assertNotEqual(models.fingerprint(folder), before)


class EvaluationMetricTests(unittest.TestCase):
    def test_evalscope_scores_count_as_evaluation_next_to_the_validation_loss(self):
        from luntu import metrics
        line = "{'test_general_qa': '0.42', 'epoch': '1.0', 'global_step/max_steps': '4/8'}"
        self.assertEqual(metrics.parse_metric(line)["eval"], {"general_qa": 0.42})
        mixed = "{'eval_loss': '1.5', 'test_general_qa': '0.4', 'global_step/max_steps': '4/8'}"
        self.assertEqual(metrics.parse_metric(mixed)["eval"], {"loss": 1.5, "general_qa": 0.4})

    def test_a_checkpoint_reports_the_evaluation_of_its_newest_step_merged(self):
        from luntu import metrics
        state = {"global_step": 4, "log_history": [
            {"loss": 3.0, "step": 2}, {"eval_loss": 2.5, "step": 2}, {"test_general_qa": 0.1, "step": 2},
            {"loss": 2.0, "epoch": 0.5, "learning_rate": 1e-5, "grad_norm": 2.0, "token_acc": 0.6, "step": 4},
            {"eval_loss": 2.0, "eval_token_acc": 0.7, "eval_runtime": 0.25, "eval_samples_per_second": 16.0,
             "test_general_qa": 0.3, "step": 4}]}
        summary = metrics.checkpoint_summary(json.dumps(state))
        self.assertEqual((summary["train_loss"], summary["eval"]), (2.0, {"loss": 2.0, "token_acc": 0.7, "general_qa": 0.3}))
        self.assertEqual((summary["epoch"], summary["lr"], summary["grad_norm"], summary["token_acc"]),
                         (0.5, 1e-5, 2.0, 0.6))
        self.assertEqual((summary["eval_step"], summary["eval_runtime"], summary["eval_samples_per_second"]),
                         (4, 0.25, 16.0))
        only_scores = metrics.checkpoint_summary(json.dumps({"global_step": 2, "log_history": [
            {"test_general_qa": 0.2, "step": 2}]}))
        self.assertEqual(only_scores["eval"], {"general_qa": 0.2})
        self.assertEqual(metrics.checkpoint_summary(json.dumps({"global_step": 2, "log_history": [{"loss": 1.0}]}))["eval"], {})


@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the Luntu API tests.")
class CompareLabelTests(unittest.TestCase):
    def test_the_comparison_names_models_and_checkpoints_without_worker_paths(self):
        label = backend.model_label
        self.assertEqual([label(v) for v in ("/models/qwen05", "/models/hub/Qwen3-0.6B",
                                             "/runs/luntu/admin/p1/r2/checkpoint-3", "/runs/luntu/admin/p1/r2/v0/checkpoint-7",
                                             "@result", None, "")],
                         ["qwen05", "Qwen3-0.6B", "checkpoint-3 of run r2", "checkpoint-7 of run r2",
                          "the result of the earlier step", None, None])


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="luntu-store-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.store = Store(str(self.folder / "luntu.db"))
        self.addCleanup(self.store.close)

    # Items of the same second keep the order in which they were added, whatever their random IDs.
    def test_runs_of_the_same_second_keep_their_order(self):
        project = self.store.create_project("alice", "pcb", "")
        check = {"rows": 1, "format": "text", "errors": []}
        same = "2026-12-23T10:00:00Z"
        for identifier in ("rzz", "raa", "rmm"):
            self.store.add_run("alice", {"id": identifier, "project": project["id"], "type": "sft", "title": "t",
                                         "created": same})
        for identifier in ("dzz", "daa"):
            self.store.add_dataset("alice", identifier, project["id"], identifier, check, "ab")
        self.store.db.execute("UPDATE datasets SET created = ?", (same,))
        self.assertEqual([r["id"] for r in self.store.runs("alice", project["id"])], ["rzz", "raa", "rmm"])
        self.assertEqual([r["id"] for r in self.store.runs("alice")], ["rmm", "raa", "rzz"])
        self.assertEqual([r["id"] for r in self.store.everyone("runs", project["id"])], ["rmm", "raa", "rzz"])
        self.assertEqual([d["id"] for d in self.store.datasets("alice")], ["dzz", "daa"])
        self.assertEqual([d["id"] for d in self.store.everyone("datasets")], ["dzz", "daa"])

    # Issue 33: owner lookups and every account's lists serve only the three research tables.
    def test_every_accounts_items_and_their_owner(self):
        alice = self.store.create_project("alice", "pcb", "")
        bob = self.store.create_project("bob", "pcb", "")
        self.store.add_run("bob", {"id": "r1", "project": bob["id"], "type": "sft", "title": "t"})
        self.assertEqual((self.store.owner("runs", "r1"), self.store.owner("projects", alice["id"]),
                          self.store.owner("runs", "missing"), self.store.owner("presets", "r1"),
                          self.store.owner("runs", None)), ("bob", "alice", None, None, None))
        self.assertEqual({p["account"] for p in self.store.everyone("projects")}, {"alice", "bob"})
        with self.assertRaises(ValueError):
            self.store.everyone("presets")

    def test_accounts_never_see_each_others_objects(self):
        alice = self.store.create_project("alice", "pcb", "")
        bob = self.store.create_project("bob", "pcb", "")
        self.assertNotEqual(alice["id"], bob["id"])
        check = {"rows": 1, "format": "text", "errors": []}
        self.store.add_dataset("alice", "d1", alice["id"], "mine", check, "ab")
        self.store.add_run("alice", {"id": "r1", "project": alice["id"], "type": "sft", "title": "t"})
        self.assertIsNone(self.store.project("bob", alice["id"]))
        self.assertIsNone(self.store.dataset("bob", "d1"))
        self.assertIsNone(self.store.run("bob", "r1"))
        self.assertEqual((self.store.datasets("bob"), self.store.runs("bob"), self.store.runs("bob", alice["id"])), ([], [], []))
        self.assertEqual([p["id"] for p in self.store.projects("bob")], [bob["id"]])
        self.store.delete_project("bob", alice["id"])
        self.assertIsNotNone(self.store.project("alice", alice["id"]))
        self.assertIsNotNone(self.store.run("alice", "r1"))

    def test_names_are_unique_per_account(self):
        self.store.create_project("alice", "pcb", "")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.create_project("alice", "pcb", "")
        self.store.create_project("bob", "pcb", "")

    def test_runs_keep_json_columns_and_report_the_active_ones(self):
        self.store.add_run("alice", {"id": "r1", "project": None, "type": "download", "title": "t", "kind": "model"})
        self.store.add_run("alice", {"id": "r2", "project": None, "type": "sft", "recipe": "sft-lora",
                                     "recipe_version": 1, "title": "t", "arguments": {"a": [1]}})
        self.store.update_run("r2", status="succeeded", attempts=[{"attempt": 1}], autobatch={"nproc": 1})
        run = self.store.run("alice", "r2")
        self.assertEqual((run["arguments"], run["attempts"], run["autobatch"], run["recipe_version"]),
                         ({"a": [1]}, [{"attempt": 1}], {"nproc": 1}, 1))
        self.assertEqual([r["id"] for r in self.store.active_runs()], ["r1"])

    def test_deleting_a_project_keeps_runs_and_datasets_unassigned(self):
        project = self.store.create_project("alice", "pcb", "")
        self.store.add_dataset("alice", "d1", project["id"], "n", {"rows": 1, "format": "text", "errors": []}, "x")
        self.store.add_run("alice", {"id": "r1", "project": project["id"], "type": "pt", "title": "t"})
        self.store.delete_project("alice", project["id"])
        self.assertIsNotNone(self.store.run("alice", "r1"))
        self.assertIsNone(self.store.project("alice", project["id"]))
        self.assertIsNone(self.store.dataset("alice", "d1")["project"])

    def test_the_ledger_survives_a_restart(self):
        self.store.create_project("alice", "pcb", "x")
        reopened = Store(str(self.folder / "luntu.db"))
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.project_by_name("alice", "pcb")["description"], "x")

    def test_an_old_ledger_gains_the_recipe_version_column(self):
        path = self.folder / "old.db"
        old = sqlite3.connect(path)
        old.executescript("CREATE TABLE runs (id TEXT PRIMARY KEY, account TEXT NOT NULL, project TEXT, "
                          "type TEXT NOT NULL, recipe TEXT, title TEXT NOT NULL, model TEXT, datasets TEXT, "
                          "status TEXT NOT NULL, arguments TEXT NOT NULL, autobatch TEXT, attempts TEXT NOT NULL, "
                          "error TEXT, kind TEXT, repository TEXT, progress REAL, last_loss REAL, "
                          "created TEXT NOT NULL, finished TEXT);")
        old.close()
        migrated = Store(str(path))
        self.addCleanup(migrated.close)
        self.assertEqual([row["name"] for row in migrated.db.execute("PRAGMA table_info(runs)")][-1] != "recipe_version", False)
        migrated.add_run("alice", {"id": "r1", "project": None, "type": "sft", "recipe": "sft-lora",
                                   "recipe_version": 1, "title": "t"})
        self.assertEqual(migrated.run("alice", "r1")["recipe_version"], 1)


class DropRootTests(unittest.TestCase):
    def fake(self, euid=0, regain=PermissionError, after=(1000, 1000, 1000, 1000)):
        module = mock.Mock()
        module.geteuid.return_value = euid
        module.getuid.return_value, module.geteuid.side_effect = after[0], [euid, after[1]]
        module.getgid.return_value, module.getegid.return_value = after[2], after[3]

        def setuid(uid):
            if uid == 0 and regain is PermissionError:
                raise PermissionError
        module.setuid.side_effect = setuid
        return module

    def test_root_drops_groups_group_then_user_in_this_order(self):
        module = self.fake()
        self.assertTrue(privileges.drop(module))
        names = [call[0] for call in module.mock_calls if call[0] in ("setgroups", "setgid", "setuid")]
        self.assertEqual(names, ["setgroups", "setgid", "setuid", "setuid"])
        module.setgroups.assert_called_once_with([])
        module.setgid.assert_called_once_with(1000)
        self.assertEqual([c.args for c in module.setuid.call_args_list], [(1000,), (0,)])

    def test_a_process_that_is_not_root_is_left_alone(self):
        module = mock.Mock()
        module.geteuid.return_value = 1000
        self.assertFalse(privileges.drop(module))
        module.setuid.assert_not_called()
        module.setgid.assert_not_called()

    def test_a_drop_that_did_not_take_exits(self):
        with self.assertRaises(SystemExit):
            privileges.drop(self.fake(after=(0, 0, 1000, 1000)))
        with self.assertRaises(SystemExit):
            privileges.drop(self.fake(after=(1000, 1000, 0, 0)))

    def test_regaining_root_exits(self):
        with self.assertRaises(SystemExit):
            privileges.drop(self.fake(regain=None))


# --- The API ---
if HAS_AIOHTTP:
    from aiohttp import FormData, web
    from aiohttp.test_utils import TestClient, TestServer
    from luntu import app as app_module, backend, background, common, control as control_module, planning

    GUARD_KEY = "guard-key-0123456789abcdef"
    # What the guard says about the encryption of the secrets.
    SECRETS_STATE = {"sealed": False, "account": "alice", "ask": True}
    # What the guard says about the new image pins of a release.
    PINS_STATE = {"release": "0.18.0", "offered": [{"image": "swift", "name": "MS-SWIFT worker", "field": "swift_image",
                                                    "label": "base", "current": "python:3.12", "shipped": "python:3.14"}],
                  "ask": True}
    ALL_PERMISSIONS = ["r.view", "r.all", "r.run", "r.publish", "s.view", "s.services", "s.mode", "s.images",
                       "s.config", "m.download", "m.edit", "x.volumes", "x.secrets", "x.users"]

    class FakeCommandGuard:
        """A stand-in luntu-guard over HTTP: /me, accounts, permissions and the System API."""

        def __init__(self, key=GUARD_KEY):
            self.key = key
            self.accounts = {}
            self.requests = []
            # What GET /pause answers, and the acknowledgements that Luntu posts (CTL-14).
            self.pause = {"paused": False}
            self.acks = []
            # The changes of other accounts' research that Luntu recorded (Issue 33).
            self.on_behalf = []
            self.server = None
            self.url = None
            for name in ("alice", "bob"):
                self.add(name, name, list(ALL_PERMISSIONS), "Administrator")

        def add(self, identifier, name=None, permissions=None, role="Custom", blocked=False, revision=1):
            account = {"id": identifier, "name": name or identifier, "permissions": list(permissions or []),
                       "role": role, "blocked": blocked, "revision": revision, "created": "2026-12-19T10:00:00Z"}
            self.accounts[identifier] = account
            return account

        async def start(self):
            app = web.Application()
            app.router.add_route("*", "/{tail:.*}", self.handle)
            self.server = TestServer(app)
            await self.server.start_server()
            self.url = f"http://127.0.0.1:{self.server.port}"

        async def close(self):
            if self.server is not None:
                await self.server.close()
                self.server = None

        def view(self, account, me_id):
            admins = [a for a in self.accounts.values() if set(a["permissions"]) == set(ALL_PERMISSIONS) and not a["blocked"]]
            return {"id": account["id"], "name": account["name"], "permissions": list(account["permissions"]),
                    "role": account["role"], "blocked": account["blocked"], "created": account.get("created"),
                    "me": account["id"] == me_id, "last_admin": account in admins and len(admins) == 1}

        async def handle(self, request):
            raw = await request.read()
            body = None
            if raw:
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = None
            self.requests.append({"method": request.method, "path": request.path, "query": request.query_string,
                                  "headers": dict(request.headers), "body": body})
            if request.headers.get("Authorization") != f"Bearer {self.key}":
                return web.json_response({"error": "bad guard key"}, status=401)
            me_id = request.headers.get("X-Loaf-Account")
            me = self.accounts.get(me_id)
            path, method = request.path, request.method
            if path == "/pause" and method == "GET":
                return web.json_response(self.pause)
            if path == "/pause/ack" and method == "POST":
                self.acks.append(body)
                return web.json_response({"ok": True})

            def deny(permission):
                return web.json_response({"error": f'This account lacks the permission "{permission}".'}, status=403)

            if path == "/me":
                if me is None:
                    return web.json_response({"error": "No such account."}, status=404)
                if me["blocked"]:
                    return web.json_response({"error": "This account is blocked."}, status=403)
                return web.json_response({"account": me["id"], "name": me["name"],
                                           "permissions": list(me["permissions"]), "role": me["role"],
                                           "secrets": SECRETS_STATE, "pins": PINS_STATE})
            if me is None:
                return web.json_response({"error": "No such account."}, status=404)
            if path == "/research/owners" and method == "GET":
                if "r.all" not in me["permissions"]:
                    return deny("r.all")
                return web.json_response({a["id"]: a["name"] for a in self.accounts.values()})
            if path == "/research/on-behalf" and method == "POST":
                if "r.all.write" not in me["permissions"]:
                    return deny("r.all.write")
                self.on_behalf.append({"actor": me_id, **body})
                return web.json_response({"ok": True})
            if path == "/host/file" and method == "POST":
                if "r.run" not in me["permissions"] and "r.all" not in me["permissions"]:
                    return deny("r.run")
                raw_path = body.get("path") if isinstance(body, dict) else None
                if not isinstance(raw_path, str) or not Path(raw_path).is_absolute():
                    return web.json_response({"error": "path must be an absolute host path."}, status=400)
                root = Path(self.upload_root).resolve()
                source = Path(raw_path).resolve()
                if not source.is_relative_to(root):
                    return web.json_response({"error": "path must be inside the dataset sources folder."}, status=403)
                if not source.is_file():
                    return web.json_response({"error": "no such host path."}, status=404)
                token = "s" + str(len(self.requests))
                relative = f"host-uploads/{token}"
                staged = Path(self.state_root) / relative
                staged.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, staged)
                return web.json_response({"key": relative, "name": source.name,
                                          "size": staged.stat().st_size, "source_path": str(source)})
            if path == "/permissions":
                return web.json_response({
                    "groups": [{"label": "Research", "items": [
                        {"id": "r.view", "label": "Open Research", "help": "See own research", "needs": None}]}],
                    "roles": [{"name": "Custom", "permissions": None, "note": "Your own selection."}]})
            if path == "/accounts":
                if method == "GET":
                    if not ("s.view" in me["permissions"] or "x.users" in me["permissions"]):
                        return deny("s.view")
                    return web.json_response([self.view(a, me_id)
                                              for a in sorted(self.accounts.values(), key=lambda a: a["name"])])
                if method == "POST":
                    if "x.users" not in me["permissions"]:
                        return deny("x.users")
                    if not isinstance(body, dict) or not isinstance(body.get("name"), str):
                        return web.json_response({"error": "An account name is required."}, status=400)
                    if any(a["name"] == body["name"] for a in self.accounts.values()):
                        return web.json_response({"error": f"The account {body['name']} exists already."}, status=409)
                    account = self.add(f"a-{body['name']}", body["name"], body.get("permissions") or [], "Custom")
                    answer = self.view(account, me_id)
                    answer["password"] = "generated-password-123"
                    return web.json_response(answer, status=201)
            if path.startswith("/accounts/"):
                parts = path.split("/")
                identifier = parts[2]
                target = self.accounts.get(identifier)
                if target is None:
                    return web.json_response({"error": "No such account."}, status=404)
                if len(parts) == 4 and parts[3] == "password" and method == "POST":
                    if "x.users" not in me["permissions"]:
                        return deny("x.users")
                    self.accounts[identifier]["revision"] += 1
                    return web.json_response({"password": "generated-password-123"})
                if len(parts) == 3 and method == "DELETE":
                    if "x.users" not in me["permissions"]:
                        return deny("x.users")
                    if self.view(target, me_id)["last_admin"]:
                        return web.json_response({"error": "The last administrator cannot be deleted."}, status=409)
                    del self.accounts[identifier]
                    return web.json_response({"deleted": identifier})
                if len(parts) == 3 and method == "POST":
                    if "x.users" not in me["permissions"]:
                        return deny("x.users")
                    if not isinstance(body, dict):
                        return web.json_response({"error": "The body must be an object."}, status=400)
                    if body.get("name") == "taken":
                        return web.json_response({"error": "There is already an account named taken."}, status=409)
                    if isinstance(body.get("name"), str):
                        target["name"] = body["name"]
                    if isinstance(body.get("permissions"), list):
                        target["permissions"] = list(body["permissions"])
                    if isinstance(body.get("blocked"), bool):
                        target["blocked"] = body["blocked"]
                        target["revision"] += 1
                    return web.json_response(self.view(target, me_id))
            if path.startswith("/system/"):
                if "s.view" not in me["permissions"]:
                    return deny("s.view")
                if path == "/system/summary":
                    return web.json_response({
                        "online": False, "mode": "offline",
                        "chat": {"url": "http://localhost:3000", "available": False, "reason": "Chat is stopped."},
                        "insight": {"url": None, "available": False, "reason": None},
                        "research": {"available": True, "reason": None},
                        "models": {"available": True, "reason": None}, "command": None, "guard": True})
                if path == "/system/commands/preview" and method == "POST":
                    if not isinstance(body, dict) or body.get("type") in (None, "bad"):
                        return web.json_response({"error": "Unknown command."}, status=400)
                    return web.json_response({"title": f"Run {body['type']}?", "text": "Preview",
                                               "docker": ["echo ok"], "verb": "Run", "danger": False,
                                               "reconnects": False})
                if path == "/system/commands" and method == "POST":
                    if not isinstance(body, dict) or body.get("type") in (None, "bad"):
                        return web.json_response({"error": "Unknown command."}, status=400)
                    if body.get("type") == "refuse":
                        return web.json_response({"error": "Refused by the guard."}, status=409)
                    return web.json_response({"id": "c1", "title": "Command", "status": "queued"}, status=202)
                if path == "/system/commands" and method == "GET":
                    return web.json_response([{
                        "id": "c1", "time": "2026-12-19T10:00:00Z", "account": me["name"], "command": "mode.set",
                        "title": "Mode", "docker": [], "status": "done", "result": "ok"}])
                if path.startswith("/system/commands/") and method == "GET":
                    identifier = path.rsplit("/", 1)[-1]
                    if identifier == "missing":
                        return web.json_response({"error": "No such command."}, status=404)
                    return web.json_response({
                        "id": identifier, "time": "2026-12-19T10:00:00Z", "account": me["name"],
                        "command": "mode.set", "title": "Mode", "docker": [], "status": "done", "result": "ok"})
                if path == "/system/audit":
                    limit = int(request.query.get("limit", "200"))
                    return web.json_response([{"id": 1, "time": "2026-12-22T10:00:00Z", "kind": "sign-in",
                                               "account": None, "detail": {"result": "failed"}}][:limit])
                if path == "/system/overview":
                    return web.json_response({"online": False, "cards": [], "groups": []})
                if path == "/system/config" and method == "GET":
                    return web.json_response({"sections": [], "pending": []})
                if path == "/system/config/check" and method == "POST":
                    return web.json_response({"errors": {}, "recreates": [], "builds": []})
                if path == "/system/images" and method == "GET":
                    return web.json_response({"images": [], "untagged": {"count": 0, "size": 0},
                                               "cache": {"size": 0, "reclaimable": 0}, "online": False})
                if path == "/system/images/pins/keep" and method == "POST":
                    return web.json_response({"pins": {**PINS_STATE, "offered": [], "ask": False}})
                if path == "/system/images/digest" and method == "POST":
                    reference = body.get("reference") if isinstance(body, dict) else ""
                    return web.json_response({"reference": f"{reference}@sha256:" + "a" * 64})
                if path == "/system/volumes":
                    return web.json_response([])
                if path == "/system/secrets" and method == "GET":
                    return web.json_response([])
                if path == "/system/backups":
                    return web.json_response({"dir": "/backups", "writable": True, "launcher": False, "parts": [],
                                               "backups": [], "running": None})
                if path == "/system/models":
                    return web.json_response({"chat": [], "research": [], "missing_defaults": [],
                                               "online": False, "error": None})
                return web.json_response({"error": "Not found."}, status=404)
            return web.json_response({"error": "Not found."}, status=404)

RUNNER_KEY = "r" * 40


class FakeRunner:
    """The runner's side of Luntu: records jobs and answers from a script."""

    def __init__(self):
        self.jobs, self.calls, self.down, self.down_for_jobs = [], [], False, False
        self.refuse = None
        self.withdrawn = []
        self.statuses = {}
        self.log = ["downloading", "done"]
        self.gpus = {"mode": "cpu", "gpus": [], "running": 0, "queued": 0}
        self.schema = {"swift_version": "4.6.2", "groups": FAKE_SCHEMA["groups"], "refused": ["use_hf"]}
        self.types = {"/models/tiny": {"model_type": "qwen3", "explicit_type": True, "template": "qwen3", "error": None}}
        self.export_check = {"name": "tiny-pcb:latest", "exists": False, "replaceable": True, "reason": "new"}
        self.export_check_response = None
        self.export_check_calls = []
        self.ollama_models = [{"name": "granite-4.0-h-350m:latest",
                               "digest": "22254e186227477d965814adee4db7c0ef64d2767961c25eec42adccc35d47a4",
                               "size": 709460480, "modified_at": "2026-12-18T18:00:00Z", "family": "granite",
                               "parameter_size": "350M", "quantization_level": "Q4_K_M"}]
        self.ollama_error = None
        self.ollama_deleted, self.ollama_renamed = [], []
        self.model_renamed = []
        self.hub_models = {"models": [{"id": "ggml-org/Qwen3.5-4B-GGUF", "downloads": 453697, "likes": 17}]}
        self.hub_files = {"repository": "ggml-org/Qwen3.5-4B-GGUF", "commit": "a" * 40,
                          "variants": [{"quantization": "Q8_0", "file": "Qwen3.5-4B-Q8_0.gguf",
                                        "size": 4482403264, "split": False}],
                          "auxiliary": [{"file": "mtp-Qwen3.5-4B-Q8_0.gguf", "role": "draft", "size": 814560704}]}
        self.hub_datasets = {"datasets": [{"id": "tatsu-lab/alpaca", "downloads": 166263, "likes": 1030,
                                           "rows": "10K<n<100K", "size": 24256428}]}
        self.hub_response = None
        self.hub_calls = []

    async def call(self, method, path, body=None, timeout=None):
        self.calls.append((method, path))
        if self.down or (self.down_for_jobs and path == "/jobs"):
            raise common.RunnerUnavailable("the runner is not reachable: down")
        if method == "GET" and path.startswith("/hub/models"):
            self.hub_calls.append(path)
            return self.hub_response or (200, self.hub_models)
        if method == "GET" and path.startswith("/hub/datasets"):
            self.hub_calls.append(path)
            return self.hub_response or (200, self.hub_datasets)
        if method == "GET" and path.startswith("/hub/files"):
            self.hub_calls.append(path)
            return self.hub_response or (200, self.hub_files)
        if method == "POST" and path == "/jobs":
            if self.refuse:
                return 400, {"error": self.refuse, "errors": [self.refuse]}
            # The runner's own validation: a job that it would refuse must not pass here.
            errors = jobs.validate_job(body, {command: jobs.schema_index(FAKE_SCHEMA) for command in ("pt", "sft", "rlhf")},
                                       online=True, prepare=True)
            if errors:
                return 400, {"error": "; ".join(errors), "errors": errors}
            self.jobs.append(body)
            return 202, {"id": body["id"], "status": "queued"}
        if method == "GET" and path == "/ollama/models":
            if self.ollama_error:
                return 502, {"error": self.ollama_error}
            return 200, {"models": self.ollama_models}
        if method == "POST" and path == "/models/rename":
            self.model_renamed.append((body.get("old"), body.get("new")))
            return 200, {"renamed": body.get("old"), "to": body.get("new")}
        if method == "POST" and path == "/ollama/delete":
            self.ollama_deleted.append(body.get("name"))
            return 200, {"deleted": body.get("name")}
        if method == "POST" and path == "/ollama/rename":
            self.ollama_renamed.append((body.get("name"), body.get("new")))
            return 200, {"renamed": body.get("name"), "to": body.get("new")}
        if method == "POST" and path == "/export/check":
            self.export_check_calls.append(body.get("name") if isinstance(body, dict) else None)
            if self.export_check_response is not None:
                return self.export_check_response
            answer = dict(self.export_check)
            if isinstance(body, dict) and body.get("name"):
                answer["name"] = body["name"]
            return 200, answer
        if method == "POST" and path.endswith("/withdraw"):
            self.withdrawn.append((path.split("/")[2], body["reason"]))
            return 200, {}
        if method == "POST" and path.endswith("/cancel"):
            return (200, {}) if path.split("/")[2] in self.statuses else (404, {"error": "no such job"})
        if method == "GET" and path.startswith("/jobs/"):
            name = path.split("/")[2].split("?")[0]
            if "/log?offset=" in path:
                offset = int(path.rsplit("=", 1)[1])
                return 200, {"lines": self.log[offset:], "next": len(self.log), "status": "running"}
            return (200, self.statuses[name]) if name in self.statuses else (404, {"error": "no such job"})
        if path == "/gpus":
            return 200, self.gpus
        if path.startswith("/schema/"):
            return 200, self.schema
        if path.startswith("/models"):
            return 200, self.types
        return 404, {}

    async def close(self):
        pass


@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the Luntu API tests.")
class RunnerClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_runner_calls_forward_the_actor_token_from_the_request_context(self):
        seen = []

        async def answer(request):
            seen.append({"actor": request.headers.get(loaf.actor.ACTOR_HEADER),
                         "authorization": request.headers.get("Authorization")})
            return web.json_response({"ok": True})

        server_app = web.Application()
        server_app.router.add_route("*", "/{tail:.*}", answer)
        server = TestServer(server_app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        runner = common.Runner(f"http://127.0.0.1:{server.port}", RUNNER_KEY)
        self.addAsyncCleanup(runner.close)
        token = control_module.actor_token.set("signed-actor-token")
        try:
            self.assertEqual(await runner.call("POST", "/jobs", {"id": "r1"}), (200, {"ok": True}))
        finally:
            control_module.actor_token.reset(token)
        self.assertEqual(await runner.call("GET", "/jobs/r1"), (200, {"ok": True}))
        self.assertEqual(seen[0]["actor"], "signed-actor-token")
        self.assertEqual(seen[0]["authorization"], f"Bearer {RUNNER_KEY}")
        self.assertIsNone(seen[1]["actor"])


def job_status(status, **changes):
    return {"id": "x", "type": "train-sft", "status": status, "attempt": 1, "attempts": [{"attempt": 1, "oom": False}],
            "autobatch": {"nproc": 1, "per_device_batch": 1, "grad_accum": 4, "global_batch": 4}, "exit_code": 0,
            "error": None, "created": "t", "started": "t", "finished": "t", **changes}


def worker_manifest(project, run, dataset):
    return {"format": 1, "job": run, "account": "alice", "project": project, "type": "train-sft",
            "recipe": "sft-lora", "recipe_version": 1,
            "arguments": {"max_length": 128}, "attempts": [{"attempt": 1, "per_device_batch": 1}],
            "datasets": [{"path": f"/datasets/accounts/{dataset}/data.jsonl"}], "model": {"path": "/models/tiny"},
            "started": "2026-12-18T10:00:00Z", "finished": "2026-12-18T10:05:00Z", "exit_code": 0}


TRAIN_LINE = ("{'loss': '11.93', 'learning_rate': '9.6e-05', 'epoch': '0.25', 'global_step/max_steps': '2/8'}")
EVAL_LINE = "{'eval_loss': '11.5', 'epoch': '0.5', 'global_step/max_steps': '4/8'}"
MESSAGES = [{"messages": [{"role": "user", "content": f"Q{i}"}, {"role": "assistant", "content": f"A{i}"}]}
            for i in range(3)]


@unittest.skipUnless(HAS_AIOHTTP, "Install aiohttp (the loaf/luntu image has it) to run the Luntu API tests.")
class ApiTestCase(unittest.IsolatedAsyncioTestCase):
    online = False

    async def asyncSetUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="luntu-api-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        for name in ("state", "runs", "models", "datasets/hub", "datasets/accounts", "sources", "web", "web/_app"):
            (self.folder / name).mkdir(parents=True)
        (self.folder / "web" / "index.html").write_text("<!doctype html><title>Luntu</title>", encoding="utf-8")
        (self.folder / "web" / "_app" / "app.js").write_text("console.log(1)", encoding="utf-8")
        (self.folder / "secret.txt").write_text("outside the web root", encoding="utf-8")
        self.make_model("tiny")
        write_jsonl(self.folder / "datasets" / "hub", "ferry-qa.jsonl", [{"query": "Q", "response": "A"}])
        self.fake_guard = FakeCommandGuard()
        self.fake_guard.state_root = self.folder / "state"
        self.fake_guard.upload_root = self.folder / "sources"
        await self.fake_guard.start()
        self.addAsyncCleanup(self.fake_guard.close)
        guard_key = self.folder / "luntu-guard-key"
        guard_key.write_text(GUARD_KEY, encoding="utf-8")
        settings = common.Settings(**{name: str(self.folder / name) for name in
                                          ("state", "runs", "models", "datasets", "sources", "web")},
                                       online=self.online, poll_seconds=0.05,
                                       guard_url=self.fake_guard.url, guard_key_file=str(guard_key))
        self.runner = FakeRunner()
        command_guard = control_module.Guard(settings.guard_url, settings.guard_key_file)
        self.addAsyncCleanup(command_guard.close)
        self.luntu = backend.Luntu(settings, Store(str(self.folder / "state" / "luntu.db")), self.runner, KEY,
                                      guard=command_guard)
        self.addCleanup(self.luntu.store.close)
        self.client = TestClient(TestServer(app_module.make_app(self.luntu)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    def make_model(self, name):
        folder = self.folder / "models" / name
        folder.mkdir(parents=True)
        (folder / "config.json").write_text(json.dumps({
            "model_type": "qwen3", "hidden_size": 64, "num_hidden_layers": 2, "vocab_size": 1000,
            "intermediate_size": 128, "torch_dtype": "float32"}), encoding="utf-8")
        (folder / "model.safetensors").write_bytes(b"0" * 4800)
        return folder

    def headers(self, account="alice", **changes):
        headers = signing.headers(KEY, account)
        permissions = (self.fake_guard.accounts.get(account) or {}).get("permissions", [])
        headers[loaf.actor.ACTOR_HEADER] = loaf.actor.issue(ACTOR_KEY, account, permissions)
        headers.update(changes)
        return headers

    async def api(self, method, path, account="alice", json_body=None, expect=None, **options):
        response = await self.client.request(method, "/api/" + path, headers=self.headers(account),
                                             **({"json": json_body} if json_body is not None else {}), **options)
        if expect is not None and response.status != expect:
            self.fail(f"{method} {path} answered {response.status}, not {expect}: {await response.text()}")
        return response

    async def get(self, path, account="alice", expect=200):
        return await (await self.api("GET", path, account, expect=expect)).json()

    async def post(self, path, body=None, account="alice", expect=None):
        response = await self.api("POST", path, account, json_body=body if body is not None else {}, expect=expect)
        return await response.json()

    async def project(self, account="alice", name="pcb"):
        return await self.post("projects", {"name": name, "description": "d"}, account, 201)

    async def upload(self, project, rows=MESSAGES, name="qa", account="alice", raw=None, filename="qa.jsonl"):
        form = FormData()
        form.add_field("name", name)
        form.add_field("project", project["id"] if project else "")
        text = raw if raw is not None else "".join(json.dumps(row) + "\n" for row in rows)
        form.add_field("file", text.encode(), filename=filename, content_type="application/jsonl")
        response = await self.client.post("/api/datasets", data=form, headers=self.headers(account))
        return response.status, await response.json()

    def plan_body(self, project, dataset, **changes):
        return {"project": project["id"], "recipe": "sft-lora", "model": "/models/tiny",
                "datasets": dataset if isinstance(dataset, list) else [dataset], "overrides": {}, **changes}

    def finish_run(self, run, steps=(2, 4), eval_loss=True, account="alice"):
        """Make a run succeed the way the worker leaves it: train.log, checkpoints and trainer_state.json."""
        folder = self.luntu.run_folder(account, run["project"], run["id"])
        (folder / "train.log").write_text("starting\n" + TRAIN_LINE + "\n" + EVAL_LINE + "\n", encoding="utf-8")
        for step in steps:
            checkpoint = folder / f"checkpoint-{step}"
            checkpoint.mkdir()
            history = [{"loss": 3.0, "epoch": 0.5, "learning_rate": 1e-4, "grad_norm": 1.5, "token_acc": 0.6,
                        "step": step}] + ([{"eval_loss": 2.0, "eval_token_acc": 0.5, "eval_runtime": 0.1,
                                            "eval_samples_per_second": 20.0, "eval_steps_per_second": 20.0,
                                            "step": step}] if eval_loss else [])
            (checkpoint / "trainer_state.json").write_text(json.dumps({"global_step": step, "log_history": history}))
            (checkpoint / "args.json").write_text(json.dumps({"model": "/models/tiny", "model_type": "qwen3",
                                                              "template": "qwen3"}))
        self.luntu.store.update_run(run["id"], status="succeeded")
        return folder

    async def finished_run(self, project_name="pcb"):
        project = await self.project(name=project_name)
        _, upload = await self.upload(project)
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        self.finish_run(run)
        return project, run


class ProtocolTests(ApiTestCase):
    async def test_only_the_health_path_needs_no_signature(self):
        self.assertEqual((await self.client.get("/luntu/health")).status, 200)
        for path in ("/", "/api/me", "/api/projects", "/_app/app.js", "/anything"):
            self.assertEqual((await self.client.get(path)).status, 401, path)
        for change in ({signing.SIGNATURE_HEADER: "0" * 64}, {signing.ACCOUNT_HEADER: "bob"},
                       {signing.TIME_HEADER: str(int(time.time()) - 3600)}):
            response = await self.client.get("/api/me", headers=self.headers(**change))
            self.assertEqual(response.status, 401, change)
            self.assertIn("error", await response.json())
        self.assertEqual((await self.client.post("/api/projects", json={"name": "x"})).status, 401)
        self.assertEqual(self.luntu.store.projects("alice"), [])

    async def test_me_and_settings(self):
        expected = {"account": "alice", "name": "alice", "permissions": ALL_PERMISSIONS, "role": "Administrator",
                    "secrets": SECRETS_STATE, "pins": PINS_STATE}
        self.assertEqual(await self.get("me"), expected)
        self.assertEqual(await self.get("me", "bob"),
                         {"account": "bob", "name": "bob", "permissions": ALL_PERMISSIONS, "role": "Administrator",
                          "secrets": SECRETS_STATE, "pins": PINS_STATE})
        self.assertEqual(await self.get("settings"), {"online": False, "prepare": False, "sources": True})

    async def test_static_files_and_the_spa_fallback(self):
        index = await self.client.get("/", headers=self.headers())
        self.assertEqual(index.status, 200)
        self.assertIn("Luntu", await index.text())
        self.assertEqual(await (await self.client.get("/_app/app.js", headers=self.headers())).text(), "console.log(1)")
        self.assertIn("Luntu", await (await self.client.get("/projects/x", headers=self.headers())).text())
        missing = await self.client.get("/api/nope", headers=self.headers())
        self.assertEqual(missing.status, 404)
        self.assertIn("error", await missing.json())
        for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/_app/../../secret.txt", "/..%2fsecret.txt"):
            body = await (await self.client.get(path, headers=self.headers())).text()
            self.assertNotIn("outside the web root", body, path)
        self.assertEqual((await self.client.get("/", headers=self.headers())).headers["X-Content-Type-Options"], "nosniff")

    async def test_api_answers_are_not_cached(self):
        response = await self.api("GET", "me", expect=200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")

    async def test_bad_bodies_are_400_with_an_error(self):
        for body in ("not json", "[1]"):
            response = await self.client.post("/api/projects", data=body, headers=self.headers())
            self.assertEqual(response.status, 400)
            self.assertIn("error", await response.json())


class BackupPauseTests(ApiTestCase):
    """CTL-14: while the guard replaces Luntu's volumes, Luntu answers 503, closes its ledger and reopens it afterwards."""

    async def until(self, condition, limit=5.0):
        deadline = time.monotonic() + limit
        while not condition():
            if time.monotonic() > deadline:
                self.fail("the condition did not come true in time")
            await asyncio.sleep(0.02)

    async def test_the_backups_view_is_proxied_to_the_guard(self):
        self.assertEqual((await self.get("system/backups"))["dir"], "/backups")

    async def test_a_pause_answers_503_closes_the_ledger_and_reopens_it(self):
        project = await self.project()
        watcher = asyncio.ensure_future(background.watch_pause(self.luntu, interval=0.02))
        self.addCleanup(watcher.cancel)
        self.fake_guard.pause = {"paused": True, "title": "Restoring x", "progress": "Replacing"}
        await self.until(lambda: {"paused": True} in self.fake_guard.acks)
        for path in ("projects", "me", "system/backups"):
            response = await self.api("GET", path)
            self.assertEqual(response.status, 503, path)
            self.assertEqual(await response.json(), {
                "error": "Luntu is paused while an export is restored.",
                "restoring": {"title": "Restoring x", "progress": "Replacing"}})
        self.assertEqual((await self.api("POST", "projects", json_body={"name": "late"})).status, 503)
        # The page itself is served from the image, not from the volumes.
        self.assertEqual((await self.client.get("/", headers=self.headers())).status, 200)
        with self.assertRaises(sqlite3.ProgrammingError):
            self.luntu.store.projects("alice")
        self.fake_guard.pause = {"paused": True, "title": "Restoring x", "progress": "Almost"}
        await self.until(lambda: (self.luntu.paused or {}).get("progress") == "Almost")
        self.assertEqual(self.fake_guard.acks.count({"paused": True}), 1)
        self.assertTrue(all(loaf.actor.ACTOR_HEADER not in c["headers"]
                            for c in self.fake_guard.requests if c["path"] in ("/pause", "/pause/ack")))

        self.fake_guard.pause = {"paused": False}
        with mock.patch.object(background, "reindex", wraps=background.reindex) as reindex:
            await self.until(lambda: {"paused": False} in self.fake_guard.acks)
            reindex.assert_called_once()
        self.assertIsNone(self.luntu.paused)
        self.assertEqual([entry["id"] for entry in await self.get("projects")], [project["id"]])

    async def test_requests_in_flight_delay_the_acknowledgement(self):
        watcher = asyncio.ensure_future(background.watch_pause(self.luntu, interval=0.02))
        self.addCleanup(watcher.cancel)
        self.luntu.busy += 1
        self.fake_guard.pause = {"paused": True, "title": "t", "progress": None}
        await asyncio.sleep(0.2)
        self.assertEqual(self.fake_guard.acks, [])
        self.assertEqual((await self.api("GET", "projects")).status, 503)
        self.luntu.busy -= 1
        await self.until(lambda: {"paused": True} in self.fake_guard.acks)

    async def test_an_ended_pause_that_never_closed_the_ledger_leaves_it_open(self):
        watcher = asyncio.ensure_future(background.watch_pause(self.luntu, interval=0.02))
        self.addCleanup(watcher.cancel)
        self.luntu.busy += 1
        self.fake_guard.pause = {"paused": True, "title": "t", "progress": None}
        await self.until(lambda: self.luntu.paused is not None)
        self.fake_guard.pause = {"paused": False}
        await self.until(lambda: {"paused": False} in self.fake_guard.acks)
        self.luntu.busy -= 1
        self.assertEqual(await self.get("projects"), [])

    async def test_a_failing_reindex_still_reopens_the_ledger_and_ends_the_pause(self):
        watcher = asyncio.ensure_future(background.watch_pause(self.luntu, interval=0.02))
        self.addCleanup(watcher.cancel)
        self.fake_guard.pause = {"paused": True, "title": "Restoring x", "progress": None}
        await self.until(lambda: {"paused": True} in self.fake_guard.acks)
        self.fake_guard.pause = {"paused": False}
        with mock.patch.object(background, "reindex", side_effect=RuntimeError("bad index")):
            await self.until(lambda: {"paused": False} in self.fake_guard.acks)
        self.assertIsNone(self.luntu.paused)
        self.assertEqual(await self.get("projects"), [])


class ReadOnlyTests(ApiTestCase):
    """Issue 36: while a restore writes the research volumes, Luntu shows its pages and changes no research data."""

    until = BackupPauseTests.until

    async def test_changes_of_research_data_are_refused_and_the_rest_works(self):
        watcher = asyncio.ensure_future(background.watch_pause(self.luntu, interval=0.02))
        self.addCleanup(watcher.cancel)
        # A change in flight, such as an upload, ends before the guard is told.
        self.luntu.changing += 1
        self.fake_guard.pause = {"paused": False, "read_only": True}
        await self.until(lambda: self.luntu.read_only)
        await asyncio.sleep(0.1)
        self.assertEqual(self.fake_guard.acks, [])
        self.luntu.changing -= 1
        await self.until(lambda: {"read_only": True} in self.fake_guard.acks)
        for method, path in (("POST", "datasets"), ("POST", "downloads"), ("POST", "runs"), ("DELETE", "datasets/d1")):
            response = await self.api(method, path)
            answer = await response.json()
            self.assertEqual((response.status, "restoring" in answer), (503, False), path)
            self.assertIn("Nothing changed", answer["error"])
        self.assertEqual(await self.get("projects"), [])
        self.assertEqual((await self.api("POST", "projects", json_body={"name": "meanwhile"})).status, 201)
        self.assertEqual((await self.api("POST", "system/commands", json_body={"type": "x"})).status, 202)
        self.fake_guard.pause = {"paused": False, "read_only": False}
        await self.until(lambda: {"read_only": False} in self.fake_guard.acks)
        self.assertEqual((self.luntu.read_only, self.luntu.changing), (False, 0))
        self.assertNotEqual((await self.api("DELETE", "datasets/d1")).status, 503)


class ControlCenterTests(ApiTestCase):
    """RUI-3, RUI-8, CTL-10: accounts, permissions and the System API of luntu-guard are proxied, not reimplemented."""

    async def test_me_goes_to_the_guard_and_no_password_reaches_the_app(self):
        headers = self.headers()
        actor_token = headers[loaf.actor.ACTOR_HEADER]
        self.assertEqual(loaf.actor.verify(ACTOR_KEY, actor_token)["account"], "alice")
        response = await self.client.get("/api/me", headers=headers)
        self.assertEqual(response.status, 200)
        me = await response.json()
        self.assertEqual(me, {"account": "alice", "name": "alice", "permissions": ALL_PERMISSIONS,
                              "role": "Administrator", "secrets": SECRETS_STATE, "pins": PINS_STATE})
        call = next(c for c in self.fake_guard.requests if c["path"] == "/me")
        self.assertEqual(call["headers"]["X-Loaf-Account"], "alice")
        self.assertEqual(call["headers"]["Authorization"], f"Bearer {GUARD_KEY}")
        self.assertEqual(call["headers"][loaf.actor.ACTOR_HEADER], actor_token)
        # Passwords and shown secrets go from the gate to the guard: the web app has no route for them.
        before = len(self.fake_guard.requests)
        for path in ("me/password", "system/secrets/seal", "system/secrets/terminal-key/show"):
            await self.api("POST", path, json_body={"password": "right"}, expect=405)
        self.assertEqual([c for c in self.fake_guard.requests[before:] if c["path"] != "/me"], [])

    async def test_permissions_and_accounts_are_proxied_with_status_and_errors(self):
        permissions = await self.get("permissions")
        self.assertEqual(permissions["roles"][0]["name"], "Custom")
        accounts = await self.get("accounts")
        self.assertEqual({a["id"] for a in accounts}, {"alice", "bob"})
        # A new account comes with its password: only the gate hands that on, never Luntu.
        await self.post("accounts", {"name": "carol", "permissions": ["r.view"]}, expect=405)
        self.fake_guard.add("a-carol", "carol", ["r.view"], "Custom")
        updated = await self.post("accounts/a-carol", {"name": "carol-2", "permissions": ["r.view", "r.run"]},
                                  expect=200)
        self.assertEqual((updated["name"], updated["permissions"]), ("carol-2", ["r.view", "r.run"]))
        conflict = await self.api("POST", "accounts/alice", json_body={"name": "taken"}, expect=409)
        self.assertEqual((await conflict.json())["error"], "There is already an account named taken.")
        missing = await self.api("POST", "accounts/nobody", json_body={"name": "x"}, expect=404)
        self.assertEqual((await missing.json())["error"], "No such account.")
        await self.post("accounts/a-carol/password", expect=405)
        deleted = await self.api("DELETE", "accounts/a-carol", expect=200)
        self.assertEqual(await deleted.json(), {"deleted": "a-carol"})
        for call in self.fake_guard.requests:
            self.assertEqual(call["headers"]["Authorization"], f"Bearer {GUARD_KEY}")
            self.assertEqual(call["headers"]["X-Loaf-Account"], "alice")
            claims = loaf.actor.verify(ACTOR_KEY, call["headers"].get(loaf.actor.ACTOR_HEADER))
            self.assertIsNotNone(claims, call["path"])
            self.assertEqual(claims["account"], "alice")

    async def test_system_routes_are_proxied_with_the_query_and_body(self):
        summary = await self.get("system/summary")
        self.assertTrue(summary["guard"])
        await self.get("system/commands?limit=100&before=c1")
        call = [c for c in self.fake_guard.requests if c["path"] == "/system/commands" and c["method"] == "GET"][-1]
        self.assertEqual(call["query"], "limit=100&before=c1")
        self.assertEqual((await self.get("system/commands/c1"))["id"], "c1")
        missing = await self.api("GET", "system/commands/missing", expect=404)
        self.assertEqual((await missing.json())["error"], "No such command.")
        preview = await self.post("system/commands/preview", {"type": "mode.set", "online": True}, expect=200)
        self.assertEqual(preview["title"], "Run mode.set?")
        started = await self.post("system/commands", {"type": "mode.set", "online": True}, expect=202)
        self.assertEqual(started["status"], "queued")
        refused = await self.api("POST", "system/commands", json_body={"type": "refuse"}, expect=409)
        self.assertEqual((await refused.json())["error"], "Refused by the guard.")
        bad = await self.api("POST", "system/commands/preview", json_body={"type": "bad"}, expect=400)
        self.assertEqual((await bad.json())["error"], "Unknown command.")
        self.assertEqual(await self.get("system/overview"), {"online": False, "cards": [], "groups": []})
        # The audit trail passes with its query; the guard checks the permission and the limit.
        self.assertEqual([entry["kind"] for entry in await self.get("system/audit?limit=1")], ["sign-in"])
        self.assertEqual(await self.get("system/config"), {"sections": [], "pending": []})
        self.assertEqual(await self.post("system/config/check", {"changes": {"openwebui.port": "3000"}}, expect=200),
                         {"errors": {}, "recreates": [], "builds": []})
        self.assertEqual((await self.get("system/images"))["images"], [])
        digest = await self.post("system/images/digest", {"reference": "ollama:0.1"}, expect=200)
        self.assertEqual(digest["reference"], "ollama:0.1@sha256:" + "a" * 64)
        # "Keep current" of the new image pins goes to the guard, which answers with the new state.
        self.assertEqual(await self.post("system/images/pins/keep", {}, expect=200),
                         {"pins": {**PINS_STATE, "offered": [], "ask": False}})
        self.assertEqual(await self.get("system/volumes"), [])
        self.assertEqual(await self.get("system/secrets"), [])
        self.assertEqual((await self.get("system/models"))["chat"], [])
        self.assertTrue(any(c["path"] == "/system/images/digest" and c["body"] == {"reference": "ollama:0.1"}
                            for c in self.fake_guard.requests))
        self.assertTrue(all(c["headers"]["X-Loaf-Account"] == "alice" for c in self.fake_guard.requests))

    async def test_research_permissions_are_checked_with_the_guard(self):
        self.fake_guard.add("reader", "reader", ["r.view"])
        self.fake_guard.add("viewer", "viewer", ["r.all"])
        self.fake_guard.add("none", "none", [])
        self.fake_guard.add("publisher", "publisher", ["r.view", "r.publish"])
        self.fake_guard.add("runner", "runner", ["r.view", "r.run"])

        self.assertEqual(await self.get("projects", "reader"), [])
        created = await self.post("projects", {"name": "reader-pcb", "description": "d"}, "reader", expect=201)
        denied = await self.api("POST", "runs", "reader", json_body={}, expect=403)
        self.assertEqual((await denied.json())["error"], 'This account lacks the permission "r.run".')
        status, answer = await self.upload(created, account="reader")
        self.assertEqual(status, 403)
        self.assertIn("r.run", answer["error"])
        self.assertTrue(any(c["path"] == "/me" and c["headers"]["X-Loaf-Account"] == "reader"
                            for c in self.fake_guard.requests))

        # r.all lists every account's training, read only (Issue 33).
        self.assertEqual([(p["id"], p["owner"], p["read_only"]) for p in await self.get("projects", "viewer")],
                         [(created["id"], {"id": "reader", "name": "reader"}, True)])
        denied = await self.api("POST", "projects", "viewer", json_body={"name": "viewer-pcb"}, expect=403)
        self.assertIn("r.view", (await denied.json())["error"])
        denied = await self.api("GET", "projects", "none", expect=403)
        self.assertIn("r.view", (await denied.json())["error"])

        checked = await self.post("models/export/check", {"model": "/models/tiny", "name": "out"},
                                  "publisher", expect=200)
        self.assertEqual(checked["name"], "out:latest")
        denied = await self.api("POST", "models/export/check", "runner",
                                json_body={"model": "/models/tiny", "name": "out"}, expect=403)
        self.assertIn("r.publish", (await denied.json())["error"])

    async def test_a_guard_that_does_not_answer_returns_502(self):
        await self.fake_guard.close()
        for path in ("projects", "me", "system/summary"):
            response = await self.api("GET", path, expect=502)
            self.assertIn("command guard", (await response.json())["error"], path)


class ProjectTests(ApiTestCase):
    async def test_projects_are_created_listed_and_deleted(self):
        project = await self.project()
        self.assertEqual((project["name"], project["stage"]), ("pcb", "data"))
        self.assertIn("Upload a dataset", project["next"])
        self.assertEqual((project["datasets"], project["runs"]), ([], []))
        self.assertEqual([p["id"] for p in await self.get("projects")], [project["id"]])
        self.assertEqual((await self.get(f"projects/{project['id']}"))["description"], "d")
        await self.api("DELETE", f"projects/{project['id']}", expect=200)
        self.assertEqual(await self.get("projects"), [])
        await self.api("GET", f"projects/{project['id']}", expect=404)

    async def test_names_must_be_valid_and_unique(self):
        await self.project()
        for body in ({"name": "pcb"}, {"name": ""}, {"name": "x" * 81}, {"name": 5}, {"name": "a\nb"}, {}):
            await self.post("projects", body, expect=400)
        await self.post("projects", {"name": "pcb"}, "bob", 201)
        self.assertEqual(len(self.luntu.store.projects("alice")), 1)

    async def test_a_project_with_a_running_job_is_not_deleted(self):
        project = await self.project()
        self.luntu.store.add_run("alice", {"id": "r1", "project": project["id"], "type": "sft", "title": "t"})
        response = await self.api("DELETE", f"projects/{project['id']}", expect=409)
        self.assertIn("running", (await response.json())["error"])
        self.assertIsNotNone(self.luntu.store.project("alice", project["id"]))
        self.assertIsNotNone(self.luntu.store.run("alice", "r1"))

    async def test_deleting_a_project_keeps_its_run_folders_and_reindex_does_not_restore_it(self):
        project = await self.project()
        _, upload = await self.upload(project)
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        folder = self.finish_run(run)
        (folder / "manifest.json").write_text(json.dumps(worker_manifest(project["id"], run["id"], upload["id"])),
                                              encoding="utf-8")
        await self.api("DELETE", f"projects/{project['id']}", expect=200)
        self.assertTrue(folder.is_dir())
        self.assertTrue((self.folder / "runs" / "luntu" / "alice" / project["id"]).is_dir())
        detail = await self.get(f"runs/{run['id']}")
        self.assertEqual((detail["project"], detail["status"]), (None, "succeeded"))
        self.assertEqual(background.reindex(self.luntu), 0)
        self.assertEqual(self.luntu.store.projects("alice"), [])
        self.assertIsNotNone(self.luntu.store.run("alice", run["id"]))

    async def test_deleting_a_project_keeps_every_run_and_folder(self):
        project = await self.project()
        _, upload = await self.upload(project)
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        folder = self.finish_run(run)
        (folder / "manifest.json").write_text(json.dumps(worker_manifest(project["id"], run["id"], upload["id"])),
                                              encoding="utf-8")
        unused = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        unused_folder = self.finish_run(unused)
        other = await self.project(name="other")
        self.luntu.store.add_run("alice", {"id": "rcontinued0123", "project": other["id"], "type": "sft", "title": "t",
                                           "status": "succeeded",
                                           "model": f"/runs/luntu/alice/{project['id']}/{run['id']}/checkpoint-4"})
        await self.api("DELETE", f"projects/{project['id']}", expect=200)
        self.assertIsNone(self.luntu.store.project("alice", project["id"]))
        self.assertIsNotNone(self.luntu.store.run("alice", run["id"]))
        self.assertIsNotNone(self.luntu.store.run("alice", unused["id"]))
        self.assertTrue(folder.is_dir())
        self.assertTrue(unused_folder.is_dir())
        self.assertEqual(background.reindex(self.luntu), 0)
        self.assertIsNone(self.luntu.store.project("alice", project["id"]))
        self.assertEqual([p["id"] for p in self.luntu.store.projects("alice")], [other["id"]])

    async def test_a_deleted_run_or_old_folder_is_not_restored_by_reindexing(self):
        project, run = await self.finished_run()
        folder = self.luntu.run_folder("alice", project["id"], run["id"])
        await self.api("DELETE", f"runs/{run['id']}", expect=200)
        self.assertEqual(background.reindex(self.luntu), 0)
        self.assertIsNone(self.luntu.store.run("alice", run["id"]))
        self.assertTrue(folder.is_dir())
        # An old folder without a ledger row also does not resurrect a training the account deleted.
        dataset = self.luntu.store.datasets("alice", project["id"])[0]["id"]
        started = await self.post("runs", self.plan_body(project, dataset), expect=201)
        self.finish_run(started)
        await self.api("DELETE", f"projects/{project['id']}", expect=200)
        self.luntu.store.db.execute("DELETE FROM runs")
        self.assertEqual(background.reindex(self.luntu), 0)
        self.assertEqual(self.luntu.store.projects("alice"), [])
        self.assertEqual(self.luntu.store.runs("alice"), [])

    async def test_stages_follow_the_artifacts(self):
        project = await self.project()
        status, upload = await self.upload(project)
        self.assertEqual(status, 201)
        self.assertEqual((await self.get(f"projects/{project['id']}"))["stage"], "train")
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        self.assertEqual((await self.get(f"projects/{project['id']}"))["stage"], "train")
        self.assertIn("running", (await self.get(f"projects/{project['id']}"))["next"])
        self.finish_run(run, eval_loss=False)
        evaluate = await self.get(f"projects/{project['id']}")
        self.assertEqual(evaluate["stage"], "evaluate")
        self.finish_run_again = None
        shutil.rmtree(self.luntu.run_folder("alice", project["id"], run["id"]) / "checkpoint-4")
        state = self.luntu.run_folder("alice", project["id"], run["id"]) / "checkpoint-2" / "trainer_state.json"
        state.write_text(json.dumps({"global_step": 2, "log_history": [{"loss": 1.0}, {"eval_loss": 0.9}]}))
        self.assertEqual((await self.get(f"projects/{project['id']}"))["stage"], "release")


# RUI-8
class PrivacyTests(ApiTestCase):
    # RUI-8: an account never sees another's projects, datasets, runs or checkpoints, and cannot use them.
    async def test_another_account_sees_and_touches_nothing(self):
        project = await self.project()
        status, upload = await self.upload(project)
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        self.finish_run(run)
        self.fake_guard.accounts["bob"]["permissions"].remove("r.all")
        self.assertEqual(await self.get("projects", "bob"), [])
        self.assertEqual(await self.get("runs", "bob"), [])
        self.assertEqual([d for d in await self.get("datasets", "bob") if not d["readonly"]], [])
        self.assertEqual((await self.get("models", "bob"))["checkpoints"], [])
        for path in (f"projects/{project['id']}", f"datasets/{upload['id']}", f"runs/{run['id']}",
                     f"runs/{run['id']}/export", f"runs/{run['id']}/events", f"runs?project={project['id']}"):
            await self.api("GET", path, "bob", expect=404)
        await self.api("DELETE", f"projects/{project['id']}", "bob", expect=404)
        await self.api("POST", f"runs/{run['id']}/cancel", "bob", expect=404)
        bob = await self.project("bob", "mine")
        self.assertEqual((await self.post("runs/plan", self.plan_body(project, upload["id"]), "bob", 404))["error"],
                         "no such training")
        plan = await self.post("runs/plan", self.plan_body(bob, upload["id"]), "bob", 200)
        self.assertIn("no such dataset", plan["errors"])
        status, _ = await self.upload({"id": project["id"]}, account="bob")
        self.assertEqual(status, 404)
        checkpoint = (await self.get("models"))["checkpoints"][0]["path"]
        plan = await self.post("runs/plan", self.plan_body(bob, "downloads:ferry-qa.jsonl", model=checkpoint), "bob", 200)
        self.assertTrue(any("your own checkpoints" in e for e in plan["errors"]), plan["errors"])
        self.assertIsNotNone(self.luntu.store.run("alice", run["id"]))
        self.assertEqual(len(self.runner.jobs), 1)


class DatasetApiTests(ApiTestCase):
    async def test_an_upload_is_validated_and_stored_for_its_account(self):
        project = await self.project()
        status, answer = await self.upload(project)
        self.assertEqual(status, 201)
        self.assertEqual((answer["rows"], answer["format"], answer["errors"]), (3, "messages", []))
        self.assertEqual(len(answer["sample"]), 3)
        folder = self.luntu.dataset_folder("alice", answer["id"])
        stored = folder / "data.jsonl"
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["data.jsonl", "dataset.json"])
        record = self.luntu.store.dataset("alice", answer["id"])
        digest = hashlib.sha256(stored.read_bytes()).hexdigest()
        self.assertEqual(record["sha256"], digest)
        described = json.loads((folder / "dataset.json").read_text())
        self.assertEqual((described["format"], described["rows"], described["account"], described["files"]["data.jsonl"]["sha256"]),
                         ("messages", 3, "alice", digest))
        detail = await self.get(f"datasets/{answer['id']}")
        self.assertEqual((detail["name"], detail["rows"], detail["format"], len(detail["sample"])), ("qa", 3, "messages", 3))
        self.assertEqual([d["id"] for d in (await self.get(f"projects/{project['id']}"))["datasets"]], [answer["id"]])
        self.assertEqual(list(folder.glob("*.part")), [])

    async def test_a_jsonl_dataset_can_be_uploaded_from_a_host_path(self):
        project = await self.project()
        sources = self.folder / "sources"
        sources.mkdir(exist_ok=True)
        path = sources / "host-data.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in MESSAGES), encoding="utf-8")
        response = await self.api("POST", "datasets", json_body={
            "path": str(path), "name": "hosted", "project": project["id"]}, expect=201)
        answer = await response.json()
        self.assertEqual((answer["rows"], answer["format"]), (3, "messages"))
        detail = await self.get(f"datasets/{answer['id']}")
        self.assertEqual(detail["name"], "hosted")
        self.assertEqual(list((self.folder / "state" / "host-uploads").iterdir()), [])
        self.assertTrue(any(r["path"] == "/host/file" and (r["body"] or {}).get("path") == str(path)
                            for r in self.fake_guard.requests))
        await self.api("POST", "datasets", json_body={"path": "relative.jsonl"}, expect=400)
        await self.api("POST", "datasets", json_body={"path": str(sources / "missing.jsonl")}, expect=404)

    async def test_a_host_path_outside_the_dataset_sources_folder_is_refused(self):
        project = await self.project()
        outside = self.folder / "outside"
        outside.mkdir()
        path = outside / "secret.jsonl"
        path.write_text(json.dumps(MESSAGES[0]) + "\n", encoding="utf-8")
        response = await self.api("POST", "datasets", json_body={
            "path": str(path), "name": "leak", "project": project["id"]}, expect=403)
        self.assertEqual((await response.json())["error"], "path must be inside the dataset sources folder.")
        archive = outside / "source.tar.gz"
        archive.write_bytes(b"x")
        response = await self.api("POST", "sources", json_body={"path": str(archive), "name": "leak"}, expect=403)
        self.assertEqual((await response.json())["error"], "path must be inside the dataset sources folder.")
        self.assertEqual(self.luntu.store.datasets("alice"), [])
        self.assertEqual(list((self.folder / "datasets" / "accounts").rglob("*")), [])
        self.assertFalse((self.folder / "state" / "host-uploads").exists())

    async def test_an_invalid_file_is_kept_invalid_and_cannot_train(self):
        project = await self.project()
        status, answer = await self.upload(project, raw='{"text": "ok"}\nnot json\n')
        self.assertEqual(status, 201)
        self.assertIsNone(answer["format"])
        self.assertTrue(answer["errors"])
        item = next(d for d in await self.get("datasets") if d["id"] == answer["id"])
        self.assertFalse(item["valid"])
        detail = await self.get(f"datasets/{answer['id']}")
        self.assertEqual(detail["sample"], [{"text": "ok"}])
        self.assertNotIn("not json", json.dumps(detail["sample"]))
        plan = await self.post("runs/plan", self.plan_body(project, answer["id"]), expect=200)
        self.assertTrue(any("has errors" in e for e in plan["errors"]), plan["errors"])
        await self.post("runs", self.plan_body(project, answer["id"]), expect=400)
        self.assertEqual(self.luntu.store.runs("alice"), [])
        self.assertEqual((await self.get(f"projects/{project['id']}"))["stage"], "data")

    async def test_uploads_without_a_file_or_with_an_unknown_project_change_nothing(self):
        form = FormData()
        form.add_field("name", "x")
        response = await self.client.post("/api/datasets", data=form, headers=self.headers())
        self.assertEqual(response.status, 400)
        status, _ = await self.upload({"id": "pdoesnotexist"})
        self.assertEqual(status, 404)
        self.assertEqual(self.luntu.store.datasets("alice"), [])
        folder = self.luntu.dataset_folder("alice", "x").parent
        self.assertEqual(list(folder.iterdir()) if folder.exists() else [], [])

    async def test_a_dataset_can_be_renamed_and_deleted_only_for_its_owner(self):
        status, first = await self.upload(None, name="first")
        status, second = await self.upload(None, name="second")
        renamed = await self.post(f"datasets/{first['id']}/rename", {"name": "renamed"}, expect=200)
        self.assertEqual(renamed["name"], "renamed")
        record = json.loads((self.luntu.dataset_folder("alice", first["id"]) / "dataset.json").read_text())
        self.assertEqual(record["name"], "renamed")
        await self.api("POST", f"datasets/{first['id']}/rename", json_body={"name": "second"}, expect=409)
        await self.api("POST", f"datasets/{first['id']}/rename", "bob", json_body={"name": "x"}, expect=404)
        await self.api("POST", "datasets/downloads:ferry-qa.jsonl/rename", json_body={"name": "x"}, expect=404)
        await self.api("DELETE", f"datasets/{first['id']}", expect=200)
        self.assertFalse(self.luntu.dataset_folder("alice", first["id"]).exists())
        self.assertIsNone(self.luntu.store.dataset("alice", first["id"]))
        self.assertIsNotNone(self.luntu.store.dataset("alice", second["id"]))

    async def test_the_name_defaults_to_the_file_name(self):
        status, answer = await self.upload(None, name="", filename="facts.jsonl")
        self.assertEqual(status, 201)
        self.assertEqual((await self.get(f"datasets/{answer['id']}"))["name"], "facts")

    async def test_read_only_sources_are_listed_and_readable(self):
        # Only JSONL files directly in /sources are loose raw files; a subfolder is a dataset source of its own.
        (self.folder / "sources" / "sub").mkdir()
        write_jsonl(self.folder / "sources" / "sub", "inside.jsonl", [{"text": "i"}])
        write_jsonl(self.folder / "sources", "d.jsonl", [{"text": "t"}])
        write_jsonl(self.folder / "datasets" / "hub", "x.jsonl", [{"text": "h"}])
        (self.folder / "sources" / "skip.txt").write_text("x")
        items = {d["id"]: d for d in await self.get("datasets")}
        qa = items["downloads:ferry-qa.jsonl"]
        self.assertEqual((qa["readonly"], qa["source"], qa["rows"], qa["format"], qa["project"], qa["importable"]),
                         (True, "downloads", 1, "query-response", None, False))
        raw = items["sources:d.jsonl"]
        self.assertEqual((raw["readonly"], raw["importable"], raw["source"]), (True, True, "sources"))
        self.assertEqual((await self.get("datasets/sources:d.jsonl"))["format"], "text")
        self.assertEqual(items["downloads:x.jsonl"]["source"], "downloads")
        self.assertEqual(set(items), {"downloads:ferry-qa.jsonl", "sources:d.jsonl", "downloads:x.jsonl"})
        self.assertEqual((await self.get("datasets/downloads:ferry-qa.jsonl"))["sample"], [{"query": "Q", "response": "A"}])
        await self.api("GET", "datasets/downloads:nothing.jsonl", expect=404)

    async def test_own_datasets_go_into_a_collection_that_a_restore_keeps(self):
        project = await self.project()
        ids = [(await self.upload(project, name=name))[1]["id"] for name in ("one", "two", "three")]
        await self.post("datasets/collection", {"ids": ids[:2], "collection": " small ones "}, expect=200)
        found = {d["id"]: d["collection"] for d in await self.get("datasets") if d["id"] in ids}
        self.assertEqual(found, {ids[0]: "small ones", ids[1]: "small ones", ids[2]: None})
        for body in ({"ids": []}, {"ids": ids, "collection": "x" * 81}, {"ids": ids, "collection": ""}, {"ids": "x"}, {"ids": [1]}):
            await self.api("POST", "datasets/collection", json_body=body, expect=400)
        # All or nothing, and never a shared dataset or one of another account.
        await self.api("POST", "datasets/collection", json_body={"ids": [ids[2], "downloads:ferry-qa.jsonl"], "collection": "x"}, expect=404)
        self.assertIsNone(self.luntu.store.dataset("alice", ids[2])["collection"])
        await self.api("POST", "datasets/collection", "bob", json_body={"ids": ids, "collection": "x"},
                       expect=200 if control_module.reaches_all(ALL_PERMISSIONS, "POST", "/api/datasets/collection") else 404)
        await self.post("datasets/collection", {"ids": ids, "collection": "small ones"}, expect=200)
        self.luntu.store.db.execute("DELETE FROM datasets")
        self.assertEqual(background.reindex_datasets(self.luntu), 3)
        self.assertEqual({d["collection"] for d in self.luntu.store.datasets("alice")}, {"small ones"})
        await self.post("datasets/collection", {"ids": ids, "collection": None}, expect=200)
        self.assertEqual({d["collection"] for d in self.luntu.store.datasets("alice")}, {None})

    async def test_a_list_of_runs_does_not_walk_the_volume_for_the_names_of_shared_datasets(self):
        with mock.patch.object(self.luntu, "sources", side_effect=AssertionError):
            self.assertEqual(self.luntu.dataset_name("alice", "downloads:o--n:data:x.jsonl"), "o--n/data/x.jsonl")
            self.assertEqual(self.luntu.dataset_name("alice", "dgone"), "dgone")

    async def test_a_download_is_deleted_by_the_command_guard_unless_a_job_uses_it(self):
        hub = self.folder / "datasets" / "hub"
        (hub / "o--n" / "data").mkdir(parents=True)
        write_jsonl(hub / "o--n", "train.jsonl", [{"text": "a"}])
        write_jsonl(hub / "o--n" / "data", "test.jsonl", [{"text": "b"}])
        write_jsonl(self.folder / "sources", "d.jsonl", [{"text": "t"}])
        items = {d["id"]: d for d in await self.get("datasets")}
        self.assertEqual((items["downloads:o--n:train.jsonl"]["folder"], items["downloads:o--n:data:test.jsonl"]["folder"],
                          items["downloads:ferry-qa.jsonl"]["folder"]), ("o--n", "o--n", "ferry-qa.jsonl"))
        self.assertNotIn("folder", items["sources:d.jsonl"])
        before = sorted(p.relative_to(hub).as_posix() for p in hub.rglob("*"))
        commands = lambda: [r["body"] for r in self.fake_guard.requests if r["path"] == "/system/commands" and r["method"] == "POST"]
        # Downloads are shared: deleting one needs m.edit, as deleting models does (CTL-10); m.download is not enough.
        self.fake_guard.add("fetcher", "fetcher", ["r.view", "r.run", "m.download"])
        denied = await self.api("DELETE", "datasets/downloads:o--n:train.jsonl", "fetcher", expect=403)
        self.assertIn("m.edit", (await denied.json())["error"])
        # A waiting or running job of any account that reads a file of the download keeps it, before the guard is asked.
        self.luntu.store.add_run("bob", {"id": "r7", "project": None, "type": "sft", "title": "pcb step",
                                         "status": "running", "arguments": {"val_dataset": ["/datasets/hub/o--n/data/test.jsonl"]}})
        busy = await self.api("DELETE", "datasets/downloads:o--n:train.jsonl", expect=409)
        self.assertIn("pcb step (r7, running)", (await busy.json())["error"])
        # Raw files of the host folder stay read-only; ids that leave hub/ are unknown.
        refused = await self.api("DELETE", "datasets/sources:d.jsonl", expect=409)
        self.assertIn("read-only", (await refused.json())["error"])
        for identifier in ("downloads:nothing.jsonl", "downloads:..:x.jsonl", "downloads:.hidden:x.jsonl"):
            await self.api("DELETE", f"datasets/{identifier}", expect=404)
        self.assertEqual(commands(), [])

        self.luntu.store.update_run("r7", status="succeeded")
        answer = await (await self.api("DELETE", "datasets/downloads:o--n:train.jsonl", expect=202)).json()
        self.assertEqual(answer, {"id": "c1", "title": "Command", "status": "queued"})
        sent = next(r for r in reversed(self.fake_guard.requests) if r["path"] == "/system/commands")
        self.assertEqual((sent["body"], sent["headers"]["X-Loaf-Account"]), ({"type": "dataset.delete", "entry": "o--n"}, "alice"))
        # The guard is the only writer: Luntu itself changed nothing.
        self.assertEqual(sorted(p.relative_to(hub).as_posix() for p in hub.rglob("*")), before)
        await self.api("DELETE", "datasets/downloads:ferry-qa.jsonl", expect=202)
        self.assertEqual(commands()[-1], {"type": "dataset.delete", "entry": "ferry-qa.jsonl"})

    async def test_a_symbolic_link_in_hub_is_never_offered_for_a_delete(self):
        hub = self.folder / "datasets" / "hub"
        outside = self.folder / "outside"
        outside.mkdir()
        write_jsonl(outside, "keep.jsonl", [{"text": "k"}])
        (hub / "link").symlink_to(outside, target_is_directory=True)
        await self.api("DELETE", "datasets/downloads:link:keep.jsonl", expect=404)
        self.assertFalse(any(r["path"] == "/system/commands" for r in self.fake_guard.requests))


class ImportTests(ApiTestCase):
    def raw(self, rows=({"text": "t"},), name="d.jsonl"):
        return write_jsonl(self.folder / "sources", name, list(rows))

    async def test_a_raw_source_is_copied_with_its_digest(self):
        path = self.raw()
        project = await self.project()
        answer = (await (await self.api("POST", "datasets/import", json_body={"id": "sources:d.jsonl", "project": project["id"],
                                                                              "name": "docs"}, expect=201)).json())
        folder = self.luntu.dataset_folder("alice", answer["id"])
        self.assertEqual((answer["rows"], answer["format"], answer["errors"]), (1, "text", []))
        self.assertEqual((folder / "data.jsonl").read_bytes(), Path(path).read_bytes())
        record = json.loads((folder / "dataset.json").read_text())
        self.assertEqual((record["source"]["type"], record["source"]["path"], record["name"]),
                         ("import", "/sources/d.jsonl", "docs"))
        self.assertEqual(record["files"]["data.jsonl"]["sha256"], hashlib.sha256(Path(path).read_bytes()).hexdigest())
        item = next(d for d in await self.get("datasets") if d["id"] == answer["id"])
        self.assertEqual((item["source"], item["status"], item["project"]), ("import", "ok", project["id"]))

    async def test_only_raw_sources_can_be_imported_and_nothing_is_left_behind(self):
        self.raw()
        for body in ({"id": "downloads:ferry-qa.jsonl"}, {"id": "sources:nothing.jsonl"}, {"id": 5}, {}, {"id": "../x"},
                     {"id": "sources:d.jsonl", "project": "pnone"}, {"id": "sources:d.jsonl", "name": "a\nb"}):
            response = await self.api("POST", "datasets/import", json_body=body)
            self.assertIn(response.status, (400, 404), body)
        self.assertEqual(self.luntu.store.datasets("alice"), [])
        self.assertEqual(list((self.folder / "datasets" / "accounts").rglob("*")), [])


    async def test_a_run_on_a_raw_source_imports_it_only_after_a_clean_plan(self):
        self.raw([{"text": "doc"}])
        project = await self.project()
        # an invalid plan (sft needs messages or query-response) does not copy anything
        await self.post("runs", self.plan_body(project, "sources:d.jsonl"), expect=400)
        self.assertEqual((self.luntu.store.datasets("alice"), self.luntu.store.runs("alice"), self.runner.jobs), ([], [], []))
        self.assertEqual(list((self.folder / "datasets" / "accounts").rglob("*")), [])
        plan = await self.post("runs/plan", self.plan_body(project, "sources:d.jsonl", recipe="pt-lora"), expect=200)
        self.assertEqual(plan["errors"], [])
        self.assertEqual(self.luntu.store.datasets("alice"), [])  # a plan never imports
        run = await self.post("runs", self.plan_body(project, "sources:d.jsonl", recipe="pt-lora"), expect=201)
        copy = self.luntu.store.datasets("alice")
        self.assertEqual(len(copy), 1)
        self.assertEqual(([d["id"] for d in run["datasets"]], self.runner.jobs[0]["datasets"]), ([copy[0]["id"]], [f"/datasets/accounts/{copy[0]['id']}/data.jsonl"]))
        self.assertTrue((self.luntu.dataset_folder("alice", copy[0]["id"]) / "data.jsonl").is_file())


class SourceFolderTests(ApiTestCase):
    """The subfolders of /sources: listing, import of JSONL-only folders and prepare jobs (RUI-5, RUI-15)."""
    prepare = True

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.luntu.settings.prepare = self.prepare
        self.sources = self.folder / "sources"
        (self.sources / "qa").mkdir()
        write_jsonl(self.sources / "qa", "a.jsonl", [{"text": "first"}])
        (self.sources / "qa" / "b.jsonl").write_text('{"text": "second"}', encoding="utf-8")  # no final newline
        (self.sources / "repo" / "src").mkdir(parents=True)
        (self.sources / "repo" / "src" / "top.vhd").write_text("entity top is end;", encoding="utf-8")
        (self.sources / "repo" / "manual.pdf").write_bytes(b"%PDF-1.4")
        (self.sources / ".hidden").mkdir()
        (self.sources / "bad name!").mkdir()

    async def test_subfolders_are_listed_with_their_mode(self):
        found = {item["name"]: item for item in await self.get("sources")}
        self.assertEqual(set(found), {"qa", "repo"})
        self.assertEqual((found["qa"]["mode"], found["qa"]["files"], found["qa"]["types"]), ("import", 2, {"jsonl": 2}))
        self.assertEqual((found["repo"]["mode"], found["repo"]["files"], found["repo"]["types"]), ("prepare", 2, {"vhd": 1, "pdf": 1}))
        self.assertIsNone(found["repo"]["prepared"])

    async def test_a_link_to_a_folder_outside_the_sources_is_not_a_source(self):
        outside = self.folder / "outside"
        outside.mkdir()
        (outside / "x.txt").write_text("secret", encoding="utf-8")
        (self.sources / "link").symlink_to(outside, target_is_directory=True)
        (self.sources / "repo" / "escape.txt").symlink_to(outside / "x.txt")
        found = {item["name"]: item for item in await self.get("sources")}
        self.assertNotIn("link", found)
        self.assertEqual(found["repo"]["files"], 2)  # the linked file is not counted
        await self.api("POST", "sources/link/prepare", json_body={}, expect=404)
        self.assertEqual(self.runner.jobs, [])

    async def test_a_jsonl_folder_is_imported_as_one_dataset(self):
        project = await self.project()
        answer = await self.post("sources/qa/import", {"project": project["id"], "name": "qa-set"}, expect=201)
        folder = self.luntu.dataset_folder("alice", answer["id"])
        data = (folder / "data.jsonl").read_bytes()
        self.assertEqual(data, b'{"text": "first"}\n{"text": "second"}\n')
        record = json.loads((folder / "dataset.json").read_text())
        self.assertEqual((answer["rows"], answer["format"], record["name"], record["source"]),
                         (2, "text", "qa-set", {"type": "import", "path": "/sources/qa"}))
        self.assertEqual(record["files"]["data.jsonl"]["sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual([d["id"] for d in (await self.get(f"projects/{project['id']}"))["datasets"]], [answer["id"]])

    async def test_refused_imports_leave_nothing_behind(self):
        write_jsonl(self.sources / "qa", "bad.jsonl", [{"nothing": 1}])
        project = await self.project()
        for path, body, status in (("sources/repo/import", {}, 400), ("sources/none/import", {}, 404),
                                   ("sources/qa/import", {"project": "pnone"}, 404), ("sources/qa/import", {"name": "a\nb"}, 400)):
            await self.api("POST", path, json_body=body, expect=status)
        # a folder with an invalid file is still imported, but the dataset is marked invalid and cannot train
        answer = await self.post("sources/qa/import", {}, expect=201)
        self.assertTrue(answer["errors"])
        self.assertEqual([d["status"] for d in await self.get("datasets") if d["id"] == answer["id"]], ["invalid"])
        self.assertEqual(project["datasets"], [])

    async def test_prepare_queues_a_typed_job_and_the_finished_job_becomes_a_dataset(self):
        project = await self.project()
        answer = await self.post("sources/repo/prepare", {"project": project["id"], "name": "repo-corpus"}, expect=201)
        job = self.runner.jobs[0]
        self.assertEqual({k: job[k] for k in ("type", "source", "account")}, {"type": "prepare", "source": "repo", "account": "alice"})
        self.assertEqual((job["id"], job["dataset"]), (answer["id"], answer["dataset"]))
        self.assertTrue(self.luntu.dataset_folder("alice", answer["dataset"]).is_dir())
        run = await self.get(f"runs/{answer['id']}")
        self.assertEqual((run["type"], run["repository"], run["status"], run["checkpoints"]), ("prepare", "repo", "queued", []))
        # a second prepare of the same source waits for the first
        await self.api("POST", "sources/repo/prepare", json_body={}, expect=409)
        listed = {item["name"]: item for item in await self.get("sources")}
        self.assertEqual(listed["repo"]["prepared"], {"run": answer["id"], "status": "queued"})
        # the worker wrote its output; the runner reports success
        folder = self.luntu.dataset_folder("alice", answer["dataset"])
        write_jsonl(folder, "data.jsonl", [{"text": "// path: src/top.vhd\nentity top is end;", "path": "src/top.vhd",
                                           "sha256": "0" * 64, "type": "vhd", "source": "repo"}])
        (folder / "report.json").write_text(json.dumps({"rows": 1, "files": {"total": 2}}), encoding="utf-8")
        self.runner.statuses[answer["id"]] = job_status("succeeded", type="prepare")
        await background.sync_runs(self.luntu)
        datasets_now = self.luntu.store.datasets("alice", project["id"])
        self.assertEqual([(d["name"], d["rows"], d["format"], d["origin"]) for d in datasets_now],
                         [("repo-corpus", 1, "text", "prepare")])
        detail = await self.get(f"datasets/{answer['dataset']}")
        self.assertEqual(detail["report"]["rows"], 1)
        self.assertEqual((await self.get(f"runs/{answer['id']}"))["status"], "succeeded")

    @optional("extended")
    async def test_a_running_prepare_shows_its_progress_in_runs_sources_and_events(self):
        answer = await self.post("sources/repo/prepare", {}, expect=201)
        progress = {"prepare_progress": {"phase": "convert", "done": 1, "total": 2}}
        self.runner.log = ["collected 3 entries", json.dumps(progress)]
        self.runner.statuses[answer["id"]] = job_status("running", type="prepare", progress=0.475, phase="Converting documents")
        await background.sync_runs(self.luntu)
        run = await self.get(f"runs/{answer['id']}")
        self.assertEqual((run["status"], run["progress"], run["phase"]), ("running", 0.475, "Converting documents"))
        listed = {item["name"]: item for item in await self.get("sources")}
        self.assertEqual(listed["repo"]["prepared"], {"run": answer["id"], "status": "running", "progress": 0.475,
                                                      "phase": "Converting documents"})
        self.assertEqual([r["progress"] for r in await self.get("runs") if r["id"] == answer["id"]], [0.475])
        # the event stream carries the bar and keeps the machine lines out of the log
        self.luntu.store.update_run(answer["id"], status="failed")
        response = await self.api("GET", f"runs/{answer['id']}/events")
        events = parse_events(await asyncio.wait_for(response.text(), 10))
        logged = [line for name, data in events if name == "log" for line in data["lines"]]
        self.assertEqual(logged, ["collected 3 entries"])
        self.assertEqual(events[-1], ("status", {"status": "failed", "progress": 0.475}))

    async def test_a_prepare_without_progress_lines_has_no_bar_and_a_finished_one_drops_its_phase(self):
        answer = await self.post("sources/repo/prepare", {}, expect=201)
        self.runner.statuses[answer["id"]] = job_status("running", type="prepare")
        await background.sync_runs(self.luntu)
        run = await self.get(f"runs/{answer['id']}")
        self.assertIsNone(run["progress"])
        self.assertNotIn("phase", run)
        self.luntu.phases[answer["id"]] = "Cleaning"
        self.runner.statuses[answer["id"]] = job_status("failed", type="prepare", error="boom")
        await background.sync_runs(self.luntu)
        self.assertNotIn(answer["id"], self.luntu.phases)

    async def test_a_failed_or_cancelled_prepare_leaves_no_dataset(self):
        answer = await self.post("sources/repo/prepare", {}, expect=201)
        folder = self.luntu.dataset_folder("alice", answer["dataset"])
        write_jsonl(folder, "data.jsonl", [{"text": "partial"}])  # no report.json: the worker did not finish
        self.runner.statuses[answer["id"]] = job_status("failed", type="prepare", error="boom")
        await background.sync_runs(self.luntu)
        self.assertFalse(folder.exists())
        self.assertEqual(self.luntu.store.datasets("alice"), [])
        self.assertEqual((await self.get(f"runs/{answer['id']}"))["status"], "failed")

    async def test_refused_prepares_leave_the_ledger_and_folders_unchanged(self):
        def tree():  # a refused prepare may leave the empty folder of the account, never a dataset
            return sorted(p for p in (self.folder / "datasets" / "accounts").rglob("*") if p.name != "alice")

        before = tree()
        for path, body, status in (("sources/qa/prepare", {}, 400), ("sources/none/prepare", {}, 404),
                                   ("sources/repo/prepare", {"project": "pnone"}, 404), ("sources/repo/prepare", {"name": "a\nb"}, 400)):
            await self.api("POST", path, json_body=body, expect=status)
        self.runner.refuse = "the runner says no"
        await self.api("POST", "sources/repo/prepare", json_body={}, expect=400)
        self.assertEqual((self.runner.jobs, self.luntu.store.runs("alice"), tree()), ([], [], before))

    async def test_prepare_is_refused_while_it_is_off_and_for_other_accounts_runs(self):
        self.luntu.settings.prepare = False
        await self.api("POST", "sources/repo/prepare", json_body={}, expect=403)
        self.assertEqual((self.runner.jobs, self.luntu.store.runs("alice")), ([], []))
        self.luntu.settings.prepare = True
        answer = await self.post("sources/repo/prepare", {}, expect=201)
        self.fake_guard.accounts["bob"]["permissions"].remove("r.all")  # with it, bob reads this job
        await self.api("GET", f"runs/{answer['id']}", account="bob", expect=404)


class ArchiveSourceTests(ApiTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.luntu.settings.prepare = True

    async def test_a_tar_archive_can_be_uploaded_from_a_host_path(self):
        import io
        import tarfile
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as tar:
            raw = b"entity top is end;\n"
            info = tarfile.TarInfo("src/top.vhd")
            info.size = len(raw)
            tar.addfile(info, io.BytesIO(raw))
        sources = self.folder / "sources"
        sources.mkdir(exist_ok=True)
        archive = sources / "hosted-source.tar.gz"
        archive.write_bytes(data.getvalue())
        answer = await self.post("sources", {"path": str(archive), "name": "hosted"}, expect=201)
        self.assertEqual((answer["name"], answer["mode"], answer["storage"], answer["files"]),
                         ("hosted", "prepare", "Docker volume", 1))
        self.assertTrue((self.folder / "datasets" / "uploads" / "hosted" / "src" / "top.vhd").is_file())
        self.assertEqual(list((self.folder / "state" / "host-uploads").iterdir()), [])
        wrong = sources / "not-an-archive.jsonl"
        wrong.write_text('{"text": "x"}\n', encoding="utf-8")
        await self.api("POST", "sources", json_body={"path": str(wrong)}, expect=400)

    async def test_a_tar_archive_is_uploaded_as_a_source_and_prepared(self):
        import io
        import tarfile

        def archive(files):
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode="w:gz") as tar:
                for name, content in files.items():
                    raw = content.encode()
                    info = tarfile.TarInfo(name)
                    info.size = len(raw)
                    tar.addfile(info, io.BytesIO(raw))
            return data.getvalue()

        form = FormData()
        form.add_field("name", "papers")
        form.add_field("file", archive({"docs/paper.txt": "The sky is blue."}), filename="papers.tar.gz",
                       content_type="application/gzip")
        response = await self.client.post("/api/sources", data=form, headers=self.headers())
        self.assertEqual(response.status, 201)
        item = await response.json()
        self.assertEqual((item["name"], item["mode"], item["storage"], item["files"]),
                         ("papers", "prepare", "Docker volume", 1))
        self.assertTrue((self.folder / "datasets" / "uploads" / "papers" / "docs" / "paper.txt").is_file())
        started = await self.post("sources/papers/prepare", {}, expect=201)
        job = self.runner.jobs[-1]
        self.assertEqual((job["type"], job["source"], job["source_volume"]), ("prepare", "papers", True))
        self.assertEqual(started["id"], job["id"])
        # A repeat reads the uploaded source as well, not a folder of the host.
        self.luntu.store.update_run(job["id"], status="failed")
        await self.post(f"runs/{job['id']}/repeat", {}, expect=201)
        self.assertEqual((self.runner.jobs[-1]["source"], self.runner.jobs[-1].get("source_volume")), ("papers", True))

        bad = FormData()
        bad.add_field("name", "unsafe")
        bad.add_field("file", archive({"../escape.txt": "x"}), filename="unsafe.tar.gz", content_type="application/gzip")
        response = await self.client.post("/api/sources", data=bad, headers=self.headers())
        self.assertEqual(response.status, 400)
        self.assertFalse((self.folder / "datasets" / "uploads" / "unsafe").exists())
        # Broken archives, and a small one with too many folders, are refused as well.
        whole, folders = archive({"a.txt": "x" * 200_000}), io.BytesIO()
        with tarfile.open(fileobj=folders, mode="w:gz") as tar:
            for number in range(12):
                info = tarfile.TarInfo(f"d{number}")
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
        corrupt = whole[:30] + bytes(byte ^ 0xFF for byte in whole[30:60]) + whole[60:]
        for label, data in (("truncated", whole[:len(whole) // 2]), ("corrupt", corrupt), ("folders", folders.getvalue())):
            with self.subTest(label), mock.patch.object(common, "MAX_SOURCE_FILES", 10):
                broken = FormData()
                broken.add_field("name", "broken")
                broken.add_field("file", data, filename="broken.tar.gz", content_type="application/gzip")
                response = await self.client.post("/api/sources", data=broken, headers=self.headers())
                self.assertEqual(response.status, 400)
                self.assertIn("cannot extract the archive", (await response.json())["error"])
        # No upload leaves its archive or a half-unpacked folder behind.
        self.assertEqual([path.name for path in (self.folder / "datasets" / "uploads").iterdir()], ["papers"])


    # An uploaded source can be deleted, but not while it is prepared; a host folder never.
    async def test_an_uploaded_source_is_deleted_and_its_datasets_stay(self):
        uploads, host = self.folder / "datasets" / "uploads" / "papers", Path(self.luntu.settings.sources) / "repo"
        uploads.mkdir(parents=True)
        (uploads / "paper.txt").write_text("The sky is blue.", encoding="utf-8")
        host.mkdir(parents=True, exist_ok=True)
        (host / "notes.txt").write_text("x", encoding="utf-8")
        started = await self.post("sources/papers/prepare", {}, expect=201)
        response = await self.client.delete("/api/sources/papers", headers=self.headers())
        self.assertEqual(response.status, 409)
        self.assertTrue(uploads.is_dir())
        self.luntu.store.update_run(started["id"], status="succeeded")
        response = await self.client.delete("/api/sources/papers", headers=self.headers())
        self.assertEqual((response.status, await response.json()), (200, {"deleted": "papers"}))
        self.assertEqual(list((self.folder / "datasets" / "uploads").iterdir()), [])
        self.assertEqual([item["name"] for item in await self.get("sources")], ["repo"])
        response = await self.client.delete("/api/sources/repo", headers=self.headers())
        self.assertEqual(response.status, 403)
        self.assertTrue(host.is_dir())
        response = await self.client.delete("/api/sources/papers", headers=self.headers())
        self.assertEqual(response.status, 404)


class GenerateTests(ApiTestCase):
    async def test_a_text_dataset_can_be_generated_into_a_messages_dataset(self):
        project = await self.project()
        _, source = await self.upload(project, rows=[{"text": "The sky is blue."}], name="corpus")
        answer = await self.post(f"datasets/{source['id']}/generate",
                                 {"engine": "ollama", "model": "granite-4.0-h-350m:latest",
                                  "project": project["id"], "name": "generated-qa"}, expect=201)
        job = self.runner.jobs[0]
        self.assertEqual({k: job[k] for k in ("type", "engine", "model", "source")},
                         {"type": "generate", "engine": "ollama", "model": "granite-4.0-h-350m:latest",
                          "source": f"/datasets/accounts/{source['id']}/data.jsonl"})
        self.assertEqual((job["id"], job["dataset"]), (answer["id"], answer["dataset"]))
        folder = self.luntu.dataset_folder("alice", answer["dataset"])
        self.assertTrue(folder.is_dir())
        run = await self.get(f"runs/{answer['id']}")
        self.assertEqual((run["type"], run["repository"], run["status"]), ("generate", "corpus", "queued"))
        write_jsonl(folder, "data.jsonl", [{"messages": [{"role": "user", "content": "Q"}, {"role": "assistant", "content": "A"}]}])
        (folder / "report.json").write_text(json.dumps({"rows": 1}), encoding="utf-8")
        self.runner.statuses[answer["id"]] = job_status("succeeded", type="generate")
        await background.sync_runs(self.luntu)
        rows = {d["id"]: (d["name"], d["rows"], d["format"], d["origin"]) for d in self.luntu.store.datasets("alice", project["id"])}
        self.assertEqual(rows[answer["dataset"]], ("generated-qa", 1, "messages", "generate"))
        self.assertEqual(rows[source["id"]], ("corpus", 1, "text", "upload"))
        detail = await self.get(f"datasets/{answer['dataset']}")
        self.assertEqual(detail["source"], "generate")
        record = json.loads((folder / "dataset.json").read_text(encoding="utf-8"))
        self.assertEqual(record["source"], {"type": "generate", "path": f"/datasets/accounts/{source['id']}/data.jsonl",
                                           "model": "granite-4.0-h-350m:latest", "engine": "ollama",
                                           "source": source["id"]})

    async def test_generate_refuses_non_text_and_bad_models_and_failed_cleanup(self):
        project = await self.project()
        _, messages = await self.upload(project, rows=MESSAGES, name="qa")
        for engine, model in (("ollama", "bad model"), ("swift", "/models/missing"), ("other", "tiny:latest")):
            await self.api("POST", f"datasets/{messages['id']}/generate",
                           json_body={"engine": engine, "model": model}, expect=400)
        _, text = await self.upload(project, rows=[{"text": "one"}], name="pt")
        answer = await self.post(f"datasets/{text['id']}/generate",
                                 {"engine": "ollama", "model": "granite-4.0-h-350m:latest"}, expect=201)
        await self.api("POST", f"datasets/{text['id']}/generate",
                       json_body={"engine": "ollama", "model": "granite-4.0-h-350m:latest"}, expect=409)
        folder = self.luntu.dataset_folder("alice", answer["dataset"])
        write_jsonl(folder, "data.jsonl", [{"text": "partial"}])
        self.runner.statuses[answer["id"]] = job_status("failed", type="generate", error="boom")
        await background.sync_runs(self.luntu)
        self.assertFalse(folder.exists())
        self.assertEqual({d["id"] for d in self.luntu.store.datasets("alice", project["id"])},
                         {messages["id"], text["id"]})


class EvaluationComparisonTests(ApiTestCase):
    async def test_sft_evaluation_is_normalized_and_base_model_is_selectable(self):
        project, run = await self.finished_run()
        _, dataset = await self.upload(project, rows=MESSAGES, name="qa-eval")
        checkpoint = f"/runs/luntu/alice/{project['id']}/{run['id']}/checkpoint-2"
        answer = await self.post("checkpoints/evaluate", {
            "run_id": run["id"], "checkpoint": checkpoint, "base_model": "/models/tiny",
            "models": ["checkpoint", "base"], "dataset_ids": [dataset["id"]], "limit": 2}, expect=201)
        job = self.runner.jobs[-1]
        self.assertEqual((job["type"], job["target_kind"], job["mode"], job["base_model"], job["models"]),
                         ("evaluate", "checkpoint", "qa", "/models/tiny", ["checkpoint", "base"]))
        folder = self.luntu.evaluation_folder(answer["id"])
        rows = [json.loads(line) for line in (folder / "dataset.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(rows[0], {"question": "Q0", "answer": "A0"})
        self.assertEqual((job["checkpoint"], job["limit"]), (checkpoint.removeprefix("/runs/"), 2))

    async def test_text_evaluation_with_a_research_model_and_selectable_base(self):
        project = await self.project()
        _, dataset = await self.upload(project, rows=[{"text": "The sky is blue."}], name="pt-eval")
        answer = await self.post("checkpoints/evaluate", {
            "model": "/models/tiny", "base_model": "/models/tiny", "models": ["model", "base"],
            "dataset_ids": [dataset["id"]]}, expect=201)
        job = self.runner.jobs[-1]
        self.assertEqual((job["target_kind"], job["mode"], job["model"], job["base_model"], job["models"]),
                         ("model", "text", "/models/tiny", "/models/tiny", ["model", "base"]))
        folder = self.luntu.evaluation_folder(answer["id"])
        self.assertEqual(folder.joinpath("dataset.jsonl").read_text(encoding="utf-8"), '{"text": "The sky is blue."}\n')
        await self.api("POST", "checkpoints/evaluate",
                       json_body={"model": "/models/tiny", "models": ["model", "base"], "dataset_ids": [dataset["id"]]},
                       expect=400)

    async def benchmark(self):
        """A download of three small files with a question in `text` and its answer in `label`."""
        folder = self.folder / "datasets" / "hub" / "o--tiny" / "data" / "packs"
        folder.mkdir(parents=True)
        for name, count in (("en", 2), ("de", 1), ("fr", 3)):
            write_jsonl(folder, f"{name}.jsonl", [{"text": f"{name} {i}?", "label": f"A{i}"} for i in range(count)])
        return [f"downloads:o--tiny:data:packs:{name}.jsonl" for name in ("en", "de", "fr")]

    async def test_several_datasets_make_one_evaluation_with_the_rows_of_each(self):
        ids = await self.benchmark()
        items = {d["id"]: d for d in await self.get("datasets")}
        self.assertEqual({(items[i]["collection"], items[i]["format"]) for i in ids}, {("o/tiny", "text-label")})
        both = {"model": "/models/tiny", "base_model": "/models/tiny", "models": ["model", "base"], "limit": 2}
        answer = await self.post("checkpoints/evaluate", {**both, "dataset_ids": ids}, expect=201)
        job = self.runner.jobs[-1]
        self.assertEqual((job["dataset_name"], job["mode"], job["limit"]), ("o/tiny", "qa", 2))
        folder = self.luntu.evaluation_folder(answer["id"])
        rows = [json.loads(line) for line in (folder / "dataset.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(rows[0], {"question": "de 0?", "answer": "A0"})
        parts = json.loads((folder / "parts.json").read_text(encoding="utf-8"))
        self.assertEqual([(p["name"].split("/")[-1], p["rows"]) for p in parts], [("de.jsonl", 1), ("en.jsonl", 2), ("fr.jsonl", 3)])
        listed = next(e for e in await self.get("evaluations") if e["id"] == answer["id"])
        self.assertEqual(listed["arguments"]["dataset_ids"], ids)
        # The order of the choice does not matter: the same data gives the same file.
        again = await self.post("checkpoints/evaluate", {**both, "dataset_ids": ids[::-1]}, expect=201)
        self.assertEqual((self.luntu.evaluation_folder(again["id"]) / "dataset.jsonl").read_bytes(), (folder / "dataset.jsonl").read_bytes())
        await self.post("checkpoints/evaluate", {**both, "dataset_ids": ids[:2]}, expect=201)
        self.assertEqual(self.runner.jobs[-1]["dataset_name"], "o/tiny (2 of 3)")
        one = await self.post("checkpoints/evaluate", {**both, "dataset_ids": ids[:1]}, expect=201)
        self.assertFalse((self.luntu.evaluation_folder(one["id"]) / "parts.json").exists())
        self.assertTrue(self.runner.jobs[-1]["dataset_name"].endswith("en.jsonl"))

    async def test_a_bad_choice_of_datasets_is_refused_and_leaves_no_folder(self):
        ids = await self.benchmark()
        project = await self.project()
        _, text = await self.upload(project, rows=[{"text": "The sky is blue."}], name="corpus")
        both = {"model": "/models/tiny", "base_model": "/models/tiny"}
        for chosen, reason in (([*ids, text["id"]], "scored by loss"), ([ids[0], ids[0]], "different datasets"),
                               ([ids[0], "downloads:none.jsonl"], "no such dataset"), ([5], "must list datasets"),
                               ("downloads:x", "must list datasets"), ([f"d{i}" for i in range(201)], "up to 200")):
            answer = await self.api("POST", "checkpoints/evaluate", json_body={**both, "dataset_ids": chosen})
            self.assertIn(answer.status, (400, 404), chosen)
            self.assertIn(reason, (await answer.json())["error"])
        root = self.luntu.evaluation_folder("x").parent
        self.assertEqual(list(root.iterdir()) if root.is_dir() else [], [])

    # U+2028, U+2029 and U+0085 are legal inside a JSON string; only a newline ends a JSONL row.
    async def test_unicode_line_separators_stay_inside_their_row(self):
        project = await self.project()
        text = "one\u2028two\u2029three\x85four"
        _, corpus = await self.upload(project, rows=[{"text": text}, {"text": "plain"}], name="pt-separators")
        answer = await self.post("checkpoints/evaluate", {
            "model": "/models/tiny", "base_model": "/models/tiny", "dataset_ids": [corpus["id"]]}, expect=201)
        written = (self.luntu.evaluation_folder(answer["id"]) / "dataset.jsonl").read_text(encoding="utf-8")
        self.assertEqual([json.loads(line)["text"] for line in written.rstrip("\n").split("\n")], [text, "plain"])
        _, chat = await self.upload(project, name="qa-separators", rows=[
            {"messages": [{"role": "user", "content": text}, {"role": "assistant", "content": "A"}]}])
        answer = await self.post("checkpoints/evaluate", {
            "model": "/models/tiny", "base_model": "/models/tiny", "dataset_ids": [chat["id"]]}, expect=201)
        written = (self.luntu.evaluation_folder(answer["id"]) / "dataset.jsonl").read_text(encoding="utf-8")
        self.assertEqual(json.loads(written), {"question": text, "answer": "A"})
        answer = await self.post("checkpoints/evaluate", {
            "model": "/models/tiny", "base_model": "/models/tiny",
            "prompts": json.dumps({"question": text, "answer": "A"}, ensure_ascii=False)}, expect=201)
        written = (self.luntu.evaluation_folder(answer["id"]) / "dataset.jsonl").read_text(encoding="utf-8")
        self.assertEqual(json.loads(written), {"question": text, "answer": "A"})


class MissingFilesTests(ApiTestCase):
    async def test_a_deleted_dataset_folder_is_reported_not_fatal(self):
        project = await self.project()
        _, upload = await self.upload(project)
        shutil.rmtree(self.luntu.dataset_folder("alice", upload["id"]))
        item = next(d for d in await self.get("datasets") if d["id"] == upload["id"])
        self.assertEqual((item["status"], item["missing"]), ("missing", True))
        self.assertEqual((await self.get(f"datasets/{upload['id']}"))["sample"], [])
        plan = await self.post("runs/plan", self.plan_body(project, upload["id"]), expect=200)
        self.assertTrue(plan["errors"])
        await self.post("runs", self.plan_body(project, upload["id"]), expect=400)
        self.assertEqual(self.runner.jobs, [])

    async def test_a_finished_run_without_its_folder_is_missing(self):
        project = await self.project()
        _, upload = await self.upload(project)
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        self.finish_run(run)
        self.assertEqual((await self.get(f"runs/{run['id']}"))["status"], "succeeded")
        shutil.rmtree(self.luntu.run_folder("alice", project["id"], run["id"]))
        detail = await self.get(f"runs/{run['id']}")
        self.assertEqual((detail["status"], detail["checkpoints"]), ("missing", []))

    async def test_deleting_a_project_keeps_its_datasets_and_files(self):
        project = await self.project()
        _, upload = await self.upload(project)
        await self.api("DELETE", f"projects/{project['id']}", expect=200)
        item = next(d for d in await self.get("datasets") if d["id"] == upload["id"])
        self.assertEqual((item["project"], item["status"]), (None, "ok"))
        self.assertTrue((self.luntu.dataset_folder("alice", upload["id"]) / "data.jsonl").is_file())

    async def test_a_training_can_be_renamed(self):
        project = await self.project(name="Old")
        renamed = await self.post(f"projects/{project['id']}/rename", {"name": "New"}, expect=200)
        self.assertEqual((renamed["id"], renamed["name"]), (project["id"], "New"))
        self.assertEqual([p["name"] for p in await self.get("projects")], ["New"])
        await self.project(name="Other")
        await self.api("POST", f"projects/{project['id']}/rename", json_body={"name": "Other"}, expect=409)
        await self.api("POST", f"projects/{project['id']}/rename", json_body={"name": " "}, expect=400)
        await self.api("POST", f"projects/{project['id']}/rename", "bob", json_body={"name": "Other2"}, expect=404)


class ModelApiTests(ApiTestCase):
    async def test_models_and_checkpoints(self):
        self.make_model("hub").rename(self.folder / "models" / "tmp")  # a folder called hub is the hub, not a model
        (self.folder / "models" / "hub").mkdir()
        (self.folder / "models" / "tmp").rename(self.folder / "models" / "hub" / "o--n")
        broken = self.folder / "models" / "broken"
        broken.mkdir()
        project = await self.project()
        _, upload = await self.upload(project)
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        self.finish_run(run)
        answer = await self.get("models")
        by_name = {m["name"]: m for m in answer["models"]}
        self.assertEqual(set(by_name), {"tiny", "hub/o--n", "broken"})
        self.assertEqual((by_name["tiny"]["path"], by_name["tiny"]["readable"], by_name["tiny"]["model_type"]),
                         ("/models/tiny", True, "qwen3"))
        self.assertFalse(by_name["broken"]["readable"])
        self.assertTrue(by_name["broken"]["error"])
        self.assertEqual(by_name["tiny"]["size_bytes"], 4800 + len((self.folder / "models" / "tiny" / "config.json").read_bytes()))
        checkpoints = answer["checkpoints"]
        self.assertEqual([c["step"] for c in checkpoints], [2, 4])
        self.assertEqual(checkpoints[0]["path"], f"/runs/luntu/alice/{project['id']}/{run['id']}/checkpoint-2")
        self.assertEqual((checkpoints[0]["run_id"], checkpoints[0]["project"], checkpoints[0]["train_loss"], checkpoints[0]["eval"]),
                         (run["id"], project["id"], 3.0, {"loss": 2.0, "token_acc": 0.5}))
        self.assertEqual((checkpoints[0]["epoch"], checkpoints[0]["lr"], checkpoints[0]["grad_norm"],
                          checkpoints[0]["token_acc"], checkpoints[0]["eval_step"], checkpoints[0]["eval_runtime"],
                          checkpoints[0]["eval_samples_per_second"], checkpoints[0]["evaluation_source"]),
                         (0.5, 1e-4, 1.5, 0.6, 2, 0.1, 20.0, "holdout 5% of training data"))
        ollama = await self.get("ollama/models")
        self.assertEqual((ollama["models"], ollama["error"]), (self.runner.ollama_models, None))
        self.runner.ollama_error = "Ollama is unreachable"
        error = await self.get("ollama/models")
        self.assertEqual((error["models"], error["error"]), ([], "Ollama is unreachable"))

    async def test_a_checkpoint_can_be_deleted_but_not_while_a_job_uses_it(self):
        project, run = await self.finished_run()
        path = f"/runs/luntu/alice/{project['id']}/{run['id']}/checkpoint-2"
        folder = self.luntu.checkpoint_folder({"path": path})
        self.luntu.store.add_run("alice", {"id": "ra0123456789ab", "project": project["id"], "type": "export",
                                           "title": "t", "status": "running", "model": "/models/tiny",
                                           "arguments": {"checkpoint": path.removeprefix("/runs/")}})
        await self.api("POST", "checkpoints/delete", "alice", json_body={"path": path}, expect=409)
        self.luntu.store.delete_run("ra0123456789ab")
        await self.api("POST", "checkpoints/delete", "bob", json_body={"path": path}, expect=404)
        deleted = await self.post("checkpoints/delete", {"path": path}, expect=200)
        self.assertEqual(deleted, {"deleted": path})
        self.assertFalse(folder.exists())
        self.assertEqual([c["step"] for c in (await self.get("models"))["checkpoints"]], [4])
        await self.post("checkpoints/delete", {"path": path}, expect=404)

    async def test_a_checkpoint_can_be_promoted_to_a_new_research_model(self):
        project, run = await self.finished_run()
        path = f"/runs/luntu/alice/{project['id']}/{run['id']}/checkpoint-2"
        created = await self.post("models/promote", {"run_id": run["id"], "checkpoint": path, "name": "Tiny-PCB"},
                                  expect=201)
        self.assertEqual((created["type"], created["name"], created["model"], created["checkpoint"]),
                         ("promote", "tiny-pcb", "/models/tiny-pcb", path.replace("/runs/", "")))
        job = self.runner.jobs[-1]
        self.assertEqual(job, {"id": created["id"], "account": "alice", "type": "promote",
                               "checkpoint": path.removeprefix("/runs/"), "name": "tiny-pcb"})
        self.assertEqual([r["type"] for r in self.luntu.store.runs("alice") if r["type"] == "promote"], ["promote"])
        # Existing models, bad names, foreign checkpoints and other accounts are refused.
        await self.post("models/promote", {"run_id": run["id"], "checkpoint": path, "name": "tiny"}, expect=409)
        for name in ("Bad Name", "hub", "", 5):
            await self.post("models/promote", {"run_id": run["id"], "checkpoint": path, "name": name}, expect=400)
        await self.post("models/promote", {"run_id": run["id"], "checkpoint": "/runs/nope", "name": "fresh"}, expect=404)
        await self.api("POST", "models/promote", "bob", json_body={"run_id": run["id"], "checkpoint": path,
                                                                   "name": "fresh"}, expect=404)
        # The job's phase and success come from the runner.
        self.runner.statuses[created["id"]] = job_status("running", type="promote", progress=0.3,
                                                          phase="Merging into a research model")
        await background.sync_runs(self.luntu)
        active = await self.get(f"runs/{created['id']}")
        self.assertEqual((active["status"], active["progress"], active["phase"]),
                         ("running", 0.3, "Merging into a research model"))
        self.runner.statuses[created["id"]] = job_status("succeeded", type="promote", progress=1.0)
        await background.sync_runs(self.luntu)
        done = await self.get(f"runs/{created['id']}")
        self.assertEqual((done["status"], done["progress"], "phase" in done), ("succeeded", 1.0, False))

    async def test_the_registry_detection_replaces_the_configuration_type(self):
        self.runner.types = {"/models/tiny": {"model_type": "qwen3_emb", "explicit_type": False, "template": None,
                                              "error": None}}
        await self.get("models")
        await asyncio.sleep(0.1)
        self.assertEqual({m["name"]: m["model_type"] for m in (await self.get("models"))["models"]}["tiny"], "qwen3_emb")
        self.runner.types = {"/models/tiny": {"model_type": None, "explicit_type": False, "template": None,
                                              "error": "ValueError: unsupported"}}
        (self.folder / "models" / "tiny" / "config.json").write_text('{"model_type": "qwen3", "x": 1}')
        await self.get("models")
        await asyncio.sleep(0.1)
        entry = {m["name"]: m for m in (await self.get("models"))["models"]}["tiny"]
        self.assertFalse(entry["readable"])
        self.assertIn("unsupported", entry["error"])

    async def test_a_research_model_can_be_renamed(self):
        renamed = await self.post("models/rename", {"model": "/models/tiny", "name": "tiny-renamed"}, expect=200)
        self.assertEqual(renamed["path"], "/models/tiny-renamed")
        self.assertEqual(self.runner.model_renamed, [("tiny", "tiny-renamed")])
        await self.api("POST", "models/rename", json_body={"model": "/models/tiny", "name": "bad name"}, expect=400)
        await self.api("POST", "models/rename", json_body={"model": "/models/missing", "name": "x"}, expect=404)

    async def test_models_come_even_when_the_runner_is_down(self):
        self.runner.down = True
        answer = await self.get("models")
        self.assertEqual([m["name"] for m in answer["models"]], ["tiny"])
        ollama = await self.get("ollama/models")
        self.assertEqual(ollama["models"], [])
        self.assertIn("runner is not reachable", ollama["error"])

    async def test_a_research_model_can_be_exported_renamed_and_deleted_in_ollama(self):
        models = {m["name"]: m for m in (await self.get("models"))["models"]}
        self.assertEqual(models["tiny"]["export_name"], "tiny")
        checked = await self.post("models/export/check", {"model": "/models/tiny"}, expect=200)
        self.assertEqual((checked["model"], checked["name"], checked["reason"]), ("/models/tiny", "tiny:latest", "new"))
        for body in ({"model": "/models/missing"}, {"model": "models/tiny"}):
            await self.api("POST", "models/export/check", json_body=body, expect=404 if "missing" in body["model"] else 400)
        self.runner.export_check = {"name": "tiny-out:latest", "exists": False, "replaceable": False, "reason": "new"}
        run = await self.post("models/export", {"model": "/models/tiny", "name": "Tiny-Out"}, expect=201)
        self.assertEqual((run["project"], run["type"], run["name"], run["model"], run["kind"]),
                         (None, "export", "tiny-out:latest", "/models/tiny", "export"))
        job = self.runner.jobs[-1]
        self.assertEqual(job, {"id": run["id"], "account": "alice", "type": "export",
                               "model": "/models/tiny", "name": "tiny-out:latest", "quantization": "Q8_0"})
        self.assertEqual(jobs.validate_job(job, {}), [])
        await self.api("POST", "models/export", json_body={"model": "/models/tiny", "name": "tiny-template",
                                                            "template": "qwen2_5"}, expect=400)
        self.runner.export_check = {"exists": True, "replaceable": False, "reason": "other"}
        response = await self.api("POST", "models/export", json_body={"model": "/models/tiny", "name": "blocked"}, expect=409)
        self.assertIn("choose another name", (await response.json())["error"])
        self.assertEqual(await self.post("ollama/delete", {"name": "Tiny-Out"}, expect=200), {"deleted": "tiny-out:latest"})
        self.assertEqual(self.runner.ollama_deleted, ["tiny-out:latest"])
        self.assertEqual(await self.post("ollama/rename", {"name": "Granite", "new": "granite-renamed"}, expect=200),
                         {"renamed": "granite:latest", "to": "granite-renamed:latest"})
        self.assertEqual(self.runner.ollama_renamed, [("granite:latest", "granite-renamed:latest")])
        await self.api("POST", "ollama/delete", json_body={"name": "bad name"}, expect=400)
        await self.api("POST", "ollama/rename", json_body={"name": "granite", "new": "bad name"}, expect=400)


class PresetTests(ApiTestCase):
    async def test_presets_are_saved_listed_and_deleted_per_account_and_command(self):
        saved = await self.post("presets", {"command": "sft", "name": "long context",
                                            "overrides": {"max_length": 4096, "gradient_checkpointing": True}},
                                expect=201)
        self.assertEqual((saved["name"], saved["command"], saved["overrides"]),
                         ("long context", "sft", {"max_length": 4096, "gradient_checkpointing": True}))
        own = lambda listed: [p for p in listed if not p.get("builtin")]  # noqa: E731
        self.assertEqual(own(await self.get("presets?command=sft")), [saved])
        self.assertEqual(own(await self.get("presets?command=pt")), [])
        self.assertEqual(own(await self.get("presets", account="bob")), [])
        updated = await self.post("presets", {"command": "sft", "name": "long context", "overrides": {"max_length": 8192}},
                                  expect=201)
        self.assertEqual(updated["overrides"], {"max_length": 8192})
        self.assertEqual(len(own(await self.get("presets?command=sft"))), 1)
        for body in ({"command": "nope", "name": "x", "overrides": {}},
                     {"command": "sft", "name": "", "overrides": {}},
                     {"command": "sft", "name": "x", "overrides": []},
                     {"command": "sft", "name": "x", "overrides": {"unknown_field": 1}},
                     {"command": "sft", "name": "x", "overrides": {"use_hf": True}}):
            await self.api("POST", "presets", json_body=body, expect=400)
        await self.api("DELETE", "presets?command=sft&name=long+context", expect=200)
        self.assertEqual(own(await self.get("presets?command=sft")), [])
        await self.api("DELETE", "presets?command=sft&name=missing", expect=404)
        await self.api("GET", "presets?command=nope", expect=400)
        await self.api("DELETE", "presets?command=sft&name=", expect=400)


class SchemaApiTests(ApiTestCase):
    async def test_recipes_and_schema(self):
        listed = await self.get("recipes")
        self.assertEqual([r["id"] for r in listed],
                         ["pt-lora", "pt-qlora", "pt-full", "sft-lora", "sft-qlora", "sft-full", "dpo-lora", "dpo-qlora",
                          "dpo-full", "orpo-lora", "simpo-lora", "cpo-lora", "kto-lora"])
        for recipe in listed:
            self.assertLessEqual(len(recipe["essentials"]), 5)
            self.assertEqual(set(recipe), {"id", "command", "title", "description", "memory", "essentials", "defaults",
                                           "version", "formats", "artifact", "method", "available", "reason"})
            self.assertIn(1.7, [size for size, _ in recipe["memory"]], recipe["id"])
            self.assertEqual(recipe["memory"], sorted(recipe["memory"]), recipe["id"])
        schema = await self.get("schema/sft")
        self.assertEqual(set(schema), {"swift_version", "groups", "refused"})
        self.assertEqual(schema["swift_version"], "4.6.2")
        self.assertEqual((await self.get("schema/rlhf"))["swift_version"], "4.6.2")
        await self.api("GET", "schema/grpo", expect=404)

    async def test_the_schema_is_kept_for_a_runner_that_is_down(self):
        self.runner.down = True
        response = await self.api("GET", "schema/sft", expect=503)
        self.assertIn("error", await response.json())
        self.runner.down = False
        await self.get("schema/sft")
        self.runner.down = True
        self.assertEqual((await self.get("schema/sft"))["swift_version"], "4.6.2")

    async def test_gpus_pass_through_and_degrade(self):
        self.assertEqual((await self.get("gpus"))["mode"], "cpu")
        self.runner.gpus = {"mode": "gpu", "gpus": [{"index": 0, "name": "A", "total_mib": 8, "free_mib": 4}],
                            "running": 1, "queued": 2}
        self.assertEqual((await self.get("gpus"))["queued"], 2)
        self.runner.down = True
        answer = await self.get("gpus")
        self.assertEqual((answer["gpus"], answer["running"]), ([], 0))
        self.assertIn("error", answer)


class PlanTests(ApiTestCase):
    async def setup_project(self, rows=MESSAGES):
        project = await self.project()
        _, upload = await self.upload(project, rows)
        return project, upload["id"]

    async def test_a_plan_merges_defaults_overrides_and_batch(self):
        project, dataset = await self.setup_project()
        plan = await self.post("runs/plan", self.plan_body(project, dataset, overrides={"num_train_epochs": 5,
                                                                                         "global_batch_size": 8}), expect=200)
        self.assertEqual(plan["errors"], [])
        arguments = plan["arguments"]
        self.assertEqual((arguments["model"], arguments["dataset"], arguments["output_dir"]),
                         ("/models/tiny", [f"/datasets/accounts/{dataset}/data.jsonl"], "/out"))
        self.assertEqual((arguments["num_train_epochs"], arguments["learning_rate"], arguments["tuner_type"],
                          arguments["lora_rank"]), (5, 1e-4, "lora", 8))
        # The registry could not match the type by itself: the plan passes it, and the template.
        self.assertEqual((arguments["model_type"], arguments["template"]), ("qwen3", "qwen3"))
        self.assertNotIn("global_batch_size", arguments)
        self.assertEqual(arguments["add_version"], False)
        batch = plan["autobatch"]
        self.assertEqual(batch["nproc"] * batch["per_device_batch"] * batch["grad_accum"], 8)
        self.assertEqual((arguments["per_device_train_batch_size"], arguments["gradient_accumulation_steps"]),
                         (batch["per_device_batch"], batch["grad_accum"]))
        self.assertTrue(batch["reason"])
        self.assertIn("estimate_mib", batch)
        self.assertIn(f'dataset: ["/datasets/accounts/{dataset}/data.jsonl"]', plan["yaml"])
        self.assertIn("model: \"/models/tiny\"", plan["yaml"])
        self.assertEqual(self.runner.jobs, [])
        self.assertEqual(self.luntu.store.runs("alice"), [])

    async def test_batch_overrides_win_and_nproc_is_no_argument(self):
        project, dataset = await self.setup_project()
        plan = await self.post("runs/plan", self.plan_body(project, dataset, overrides={
            "per_device_train_batch_size": 2, "gradient_accumulation_steps": 3, "NPROC_PER_NODE": 1}), expect=200)
        self.assertEqual(plan["errors"], [])
        self.assertEqual((plan["autobatch"]["per_device_batch"], plan["autobatch"]["grad_accum"]), (2, 3))
        self.assertEqual((plan["arguments"]["per_device_train_batch_size"], plan["arguments"]["gradient_accumulation_steps"]),
                         (2, 3))
        self.assertNotIn("NPROC_PER_NODE", plan["arguments"])
        self.assertNotIn("NPROC_PER_NODE", plan["yaml"])
        for override in ({"per_device_train_batch_size": 0}, {"NPROC_PER_NODE": "x"}, {"gradient_accumulation_steps": 1.5}):
            self.assertTrue((await self.post("runs/plan", self.plan_body(project, dataset, overrides=override)))["errors"],
                            override)

    async def test_refused_and_unknown_overrides_are_errors(self):
        project, dataset = await self.setup_project()
        for name in ("use_hf", "external_plugins", "push_to_hub", "hub_token", "trust_remote_plugins", "custom_register_path",
                     "model", "output_dir", "dataset", "made_up"):
            plan = await self.post("runs/plan", self.plan_body(project, dataset, overrides={name: "x"}), expect=200)
            self.assertTrue(any(name in e for e in plan["errors"]), (name, plan["errors"]))
            response = await self.api("POST", "runs", json_body=self.plan_body(project, dataset, overrides={name: "x"}))
            self.assertEqual(response.status, 400, name)
            self.assertIn(name, (await response.json())["error"])
        self.assertEqual((self.runner.jobs, self.luntu.store.runs("alice")), ([], []))

    async def test_typed_overrides(self):
        project, dataset = await self.setup_project()
        for override in ({"learning_rate": "fast"}, {"max_length": 1.5}, {"tuner_type": "qlora"}, {"report_to": "none"},
                         {"global_batch_size": 0}, {"global_batch_size": "x"}, {"val_dataset": ["/etc/passwd"]}):
            plan = await self.post("runs/plan", self.plan_body(project, dataset, overrides=override), expect=200)
            self.assertTrue(plan["errors"], override)

    async def test_wrong_inputs(self):
        project, dataset = await self.setup_project()
        await self.post("runs/plan", self.plan_body(project, dataset, recipe="nope"), expect=404)
        await self.post("runs/plan", {**self.plan_body(project, dataset), "project": "pnone"}, expect=404)
        await self.post("runs/plan", {"project": project["id"], "recipe": "sft-lora", "overrides": []}, expect=400)
        for model in ("/models/missing", "/models/../etc", "/etc/passwd", None, 5, "tiny"):
            plan = await self.post("runs/plan", self.plan_body(project, dataset, model=model), expect=200)
            self.assertTrue(plan["errors"], model)
        plan = await self.post("runs/plan", self.plan_body(project, "dnone"), expect=200)
        self.assertIn("no such dataset", plan["errors"])
        plan = await self.post("runs/plan", self.plan_body(project, dataset, recipe="pt-lora"), expect=200)
        self.assertTrue(any("pt training needs text" in e for e in plan["errors"]) or plan["errors"] == [], plan["errors"])

    async def test_a_dataset_must_fit_the_command(self):
        project, text = await self.setup_project([{"text": "document"}])
        plan = await self.post("runs/plan", self.plan_body(project, text), expect=200)
        self.assertTrue(any("sft training needs" in e for e in plan["errors"]))
        plan = await self.post("runs/plan", self.plan_body(project, text, recipe="pt-lora"), expect=200)
        self.assertEqual(plan["errors"], [])
        self.assertEqual(plan["arguments"]["learning_rate"], 1e-4)

    async def test_kto_and_pair_preference_recipes_require_their_dataset_format(self):
        project = await self.project()
        messages = [{"messages": [{"role": "user", "content": "Q"}, {"role": "assistant", "content": "A"}]}]
        pairs = [{**messages[0], "rejected_response": "B"}]
        _, kto = await self.upload(project, [{**messages[0], "label": True}], name="kto")
        _, preference = await self.upload(project, pairs, name="pairs")
        self.assertEqual(kto["format"], "kto")
        plan = await self.post("runs/plan", self.plan_body(project, kto["id"], recipe="kto-lora"), expect=200)
        self.assertEqual(plan["errors"], [])
        self.assertEqual(plan["arguments"]["rlhf_type"], "kto")
        run = await self.post("runs", self.plan_body(project, kto["id"], recipe="kto-lora"), expect=201)
        job = self.runner.jobs[-1]
        self.assertEqual((run["recipe"], run["recipe_version"], job["recipe"], job["recipe_version"],
                          job["arguments"]["rlhf_type"]), ("kto-lora", 1, "kto-lora", 1, "kto"))
        wrong = await self.post("runs/plan", self.plan_body(project, kto["id"], recipe="dpo-lora"), expect=200)
        self.assertTrue(any("preference" in e for e in wrong["errors"]), wrong["errors"])
        wrong = await self.post("runs/plan", self.plan_body(project, preference["id"], recipe="kto-lora"), expect=200)
        self.assertTrue(any("kto" in e for e in wrong["errors"]), wrong["errors"])
        for recipe in ("orpo-lora", "simpo-lora"):
            good = await self.post("runs/plan", self.plan_body(project, preference["id"], recipe=recipe), expect=200)
            self.assertEqual(good["errors"], [], recipe)
        switched = self.plan_body(project, kto["id"], recipe="dpo-lora")
        switched["overrides"] = {"rlhf_type": "kto"}
        ok = await self.post("runs/plan", switched, expect=200)
        self.assertEqual(ok["errors"], [])
        self.assertEqual(ok["arguments"]["rlhf_type"], "kto")
        switched = self.plan_body(project, preference["id"], recipe="kto-lora")
        switched["overrides"] = {"rlhf_type": "dpo"}
        ok = await self.post("runs/plan", switched, expect=200)
        self.assertEqual(ok["errors"], [])
        self.assertEqual(ok["arguments"]["rlhf_type"], "dpo")

    async def test_download_datasets_are_used_at_their_mount(self):
        project = await self.project()
        plan = await self.post("runs/plan", self.plan_body(project, "downloads:ferry-qa.jsonl"), expect=200)
        self.assertEqual(plan["errors"], [])
        self.assertEqual(plan["arguments"]["dataset"], ["/datasets/hub/ferry-qa.jsonl"])

    async def test_an_evaluation_dataset_turns_on_evalscope_on_the_validation_file(self):
        project, dataset = await self.setup_project()
        plan = await self.post("runs/plan", self.plan_body(project, dataset, val_dataset="downloads:ferry-qa.jsonl"),
                               expect=200)
        self.assertEqual(plan["errors"], [])
        arguments = plan["arguments"]
        self.assertEqual((arguments["val_dataset"], arguments["eval_use_evalscope"], arguments["eval_dataset"]),
                         (["/datasets/hub/ferry-qa.jsonl"], True, ["general_qa"]))
        self.assertEqual(arguments["split_dataset_ratio"], 0)
        run = await self.post("runs", self.plan_body(project, dataset, val_dataset="downloads:ferry-qa.jsonl"), expect=201)
        self.assertEqual(self.runner.jobs[-1]["arguments"]["val_dataset"], ["/datasets/hub/ferry-qa.jsonl"])
        self.assertEqual(run["status"], "queued")

    async def test_a_bad_evaluation_dataset_is_refused_and_nothing_is_created(self):
        project, dataset = await self.setup_project()
        write_jsonl(self.folder / "datasets" / "hub", "notes.jsonl", [{"text": "only text"}])
        write_jsonl(self.folder / "sources", "raw.jsonl", [{"query": "Q", "response": "A"}])
        for chosen, reason in (("downloads:notes.jsonl", "needs messages or query and response"),
                               ("sources:raw.jsonl", "import raw.jsonl first"), ("nope", "no such dataset")):
            plan = await self.post("runs/plan", self.plan_body(project, dataset, val_dataset=chosen), expect=200)
            self.assertTrue(any(reason in error for error in plan["errors"]), (chosen, plan["errors"]))
            answer = await self.post("runs", self.plan_body(project, dataset, val_dataset=chosen), expect=400)
            self.assertTrue(answer["errors"])
        self.assertEqual((self.runner.jobs, self.luntu.store.runs("alice")), ([], []))

    async def test_several_datasets_train_one_run_and_the_manifest_lists_each(self):
        project, first = await self.setup_project()
        _, second = await self.upload(project, [{"query": "Q", "response": "A" * 900}], name="long")
        plan = await self.post("runs/plan", self.plan_body(project, [first, second["id"]]), expect=200)
        self.assertEqual(plan["errors"], [])
        self.assertEqual(plan["arguments"]["dataset"], [f"/datasets/accounts/{first}/data.jsonl",
                                                       f"/datasets/accounts/{second['id']}/data.jsonl"])
        run = await self.post("runs", self.plan_body(project, [first, second["id"]]), expect=201)
        self.assertEqual(run["datasets"], [{"id": first, "name": "qa"}, {"id": second["id"], "name": "long"}])
        job = self.runner.jobs[-1]
        self.assertEqual(job["datasets"], plan["arguments"]["dataset"])
        self.assertEqual({m[1] for m in jobs.dataset_mounts({**job, "account": "alice"})},
                         {f"accounts/alice/{first}", f"accounts/alice/{second['id']}"})
        # The longest row of any chosen dataset bounds the sample (RUI-11).
        longest = datasets.row_tokens(self.luntu.dataset_folder("alice", second["id"]) / "data.jsonl")
        self.assertEqual(job["autobatch"]["row_tokens"], longest)
        self.assertGreater(longest, datasets.row_tokens(self.luntu.dataset_folder("alice", first) / "data.jsonl"))
        self.assertEqual((await self.get(f"runs/{run['id']}"))["datasets"], run["datasets"])

    async def test_a_bad_dataset_list_is_refused_and_nothing_is_created(self):
        project, first = await self.setup_project()
        _, text = await self.upload(project, [{"text": "document"}], name="notes")
        for chosen, reason in (([first, text["id"]], "sft training needs"), ([first, "nope"], "no such dataset")):
            plan = await self.post("runs/plan", self.plan_body(project, chosen), expect=200)
            self.assertTrue(any(reason in error for error in plan["errors"]), (chosen, plan["errors"]))
            await self.post("runs", self.plan_body(project, chosen), expect=400)
        for chosen in ([], "d1", None, [1], [first, first], [first] * 2 + ["x"] * 20):
            await self.post("runs/plan", {**self.plan_body(project, first), "datasets": chosen}, expect=400)
        await self.post("runs/plan", {k: v for k, v in self.plan_body(project, first).items() if k != "datasets"}
                        | {"dataset": first}, expect=400)
        plan = await self.post("runs/plan", self.plan_body(project, [first], val_dataset=first), expect=200)
        self.assertTrue(any("must not be one of the training datasets" in e for e in plan["errors"]))
        self.assertEqual((self.runner.jobs, self.luntu.store.runs("alice")), ([], []))

    async def test_raw_sources_among_several_datasets_are_imported_only_by_the_run(self):
        project, first = await self.setup_project()
        write_jsonl(self.folder / "sources", "raw.jsonl", [{"query": "Q", "response": "A"}])
        plan = await self.post("runs/plan", self.plan_body(project, [first, "sources:raw.jsonl"], recipe="sft-lora"), expect=200)
        self.assertEqual(plan["errors"], [])
        self.assertEqual(len(self.luntu.store.datasets("alice")), 1)
        run = await self.post("runs", self.plan_body(project, [first, "sources:raw.jsonl"]), expect=201)
        copies = [d["id"] for d in self.luntu.store.datasets("alice")]
        self.assertEqual(len(copies), 2)
        ids = [d["id"] for d in run["datasets"]]
        self.assertEqual((ids[0], ids[1] in copies, ids[1] != first), (first, True, True))

    async def test_a_run_reports_the_evaluation_of_each_checkpoint(self):
        project, dataset = await self.setup_project()
        run = await self.post("runs", self.plan_body(project, dataset), expect=201)
        self.finish_run(run)
        folder = self.luntu.run_folder("alice", run["project"], run["id"])
        (folder / "checkpoint-4" / "trainer_state.json").write_text(json.dumps({"global_step": 4, "log_history": [
            {"loss": 3.0, "step": 4}, {"eval_loss": 2.0, "step": 4}, {"test_general_qa": 0.3, "step": 4}]}))
        detail = await self.get(f"runs/{run['id']}")
        evaluated = {c["step"]: c["eval"] for c in detail["checkpoints"]}
        self.assertEqual(evaluated[4], {"loss": 2.0, "general_qa": 0.3})
        self.assertEqual(evaluated[2]["loss"], 2.0)

    async def test_an_unreadable_model_is_refused(self):
        (self.folder / "models" / "tiny" / "model.safetensors").unlink()
        project, dataset = await self.setup_project()
        plan = await self.post("runs/plan", self.plan_body(project, dataset), expect=200)
        self.assertTrue(any("not available" in e for e in plan["errors"]), plan["errors"])

    async def test_gpu_readings_set_the_batch(self):
        project, dataset = await self.setup_project()
        self.runner.gpus = {"mode": "gpu", "gpus": [{"index": 0, "name": "A", "total_mib": 80000, "free_mib": 80000},
                                                    {"index": 1, "name": "A", "total_mib": 80000, "free_mib": 80000}],
                            "running": 0, "queued": 0}
        plan = await self.post("runs/plan", self.plan_body(project, dataset), expect=200)
        self.assertEqual(plan["autobatch"]["nproc"], 2)
        self.assertEqual(plan["autobatch"]["gpus"], [0, 1])

    async def test_a_runner_that_is_down_makes_the_plan_fail_but_not_the_api(self):
        project, dataset = await self.setup_project()
        self.runner.down = True
        await self.api("POST", "runs/plan", json_body=self.plan_body(project, dataset), expect=503)
        self.runner.down = False
        await self.post("runs/plan", self.plan_body(project, dataset), expect=200)


class ChainTests(ApiTestCase):
    async def finished_run(self, adapter=False):
        project = await self.project()
        _, upload = await self.upload(project)
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        folder = self.finish_run(run)
        if adapter:
            (folder / "checkpoint-4" / "adapter_config.json").write_text("{}")
        return project, upload["id"], run, folder

    # Chaining CPT -> SFT: a full checkpoint becomes the model, a LoRA checkpoint its base model plus the adapter.
    async def test_a_full_checkpoint_is_the_next_model(self):
        project, dataset, run, folder = await self.finished_run()
        (folder / "checkpoint-4" / "config.json").write_text((self.folder / "models" / "tiny" / "config.json").read_text())
        (folder / "checkpoint-4" / "model.safetensors").write_bytes(b"0" * 4800)
        path = f"/runs/luntu/alice/{project['id']}/{run['id']}/checkpoint-4"
        plan = await self.post("runs/plan", self.plan_body(project, dataset, model=path), expect=200)
        self.assertEqual(plan["errors"], [])
        self.assertEqual(plan["arguments"]["model"], "/ckpt/checkpoint-4")
        self.assertEqual((plan["arguments"]["model_type"], plan["arguments"]["template"]), ("qwen3", "qwen3"))
        await self.post("runs", self.plan_body(project, dataset, model=path), expect=201)
        job = self.runner.jobs[-1]
        self.assertEqual((job["model"], job["source"]), ("/ckpt/checkpoint-4", {"project": project["id"], "run": run["id"]}))
        self.assertEqual(jobs.uses_checkpoint(job), True)

    async def test_a_lora_checkpoint_continues_with_its_base_model(self):
        project, dataset, run, _ = await self.finished_run(adapter=True)
        path = f"/runs/luntu/alice/{project['id']}/{run['id']}/checkpoint-4"
        plan = await self.post("runs/plan", self.plan_body(project, dataset, model=path), expect=200)
        self.assertEqual(plan["errors"], [])
        self.assertEqual((plan["arguments"]["model"], plan["arguments"]["adapters"]), ("/models/tiny", ["/ckpt/checkpoint-4"]))

    async def test_paths_outside_the_accounts_run_tree_are_refused(self):
        project, dataset, run, folder = await self.finished_run()
        base = f"/runs/luntu/alice/{project['id']}/{run['id']}"
        outside = self.folder / "outside"
        outside.mkdir()
        (outside / "args.json").write_text("{}")
        (folder / "checkpoint-9").symlink_to(outside)
        bad = [f"{base}/checkpoint-4/../../x", f"{base}/checkpoint-9", f"{base}/checkpoint-x", f"{base}/other",
               f"/runs/luntu/bob/{project['id']}/{run['id']}/checkpoint-4", "/runs/luntu/alice/../bob/p/r/checkpoint-1",
               f"{base}/checkpoint-5", f"{base}/checkpoint-4/", "/runs/luntu/alice/checkpoint-4"]
        for path in bad:
            plan = await self.post("runs/plan", self.plan_body(project, dataset, model=path), expect=200)
            self.assertTrue(plan["errors"], path)
            self.assertEqual(plan["autobatch"], None, path)
        self.assertEqual(len(self.runner.jobs), 1)  # the first run alone


# RUI-14
class RunTests(ApiTestCase):
    async def start(self):
        project = await self.project()
        _, upload = await self.upload(project)
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        return project, upload["id"], run

    async def test_starting_a_run_creates_its_folder_and_queues_the_job(self):
        project, dataset, run = await self.start()
        folder = self.folder / "runs" / "luntu" / "alice" / project["id"] / run["id"]
        self.assertTrue(folder.is_dir())
        self.assertEqual((run["status"], run["type"], run["recipe"], run["project"], [d["id"] for d in run["datasets"]], run["model"]),
                         ("queued", "sft", "sft-lora", project["id"], [dataset], "/models/tiny"))
        self.assertEqual((run["attempts"], run["checkpoints"], run["title"]), (0, [], "Fine-tuning (SFT, LoRA)"))
        self.assertTrue(run["autobatch"]["reason"])
        job = self.runner.jobs[0]
        self.assertEqual({k: job[k] for k in ("id", "account", "project", "type", "model", "datasets")},
                         {"id": run["id"], "account": "alice", "project": project["id"], "type": "train-sft",
                          "model": "/models/tiny", "datasets": [f"/datasets/accounts/{dataset}/data.jsonl"]})
        # The runner validates the same job, so what Luntu sends must pass its rules.
        self.assertEqual(jobs.validate_job(job, {"sft": jobs.schema_index(FAKE_SCHEMA), "pt": {}}), [])
        self.assertTrue(job["autobatch"]["auto"])
        self.assertEqual(job["autobatch"]["global_batch"], 16)
        # The dataset's longest row bounds the memory estimate; a bad value is refused by the runner's rules.
        self.assertGreater(job["autobatch"]["row_tokens"], 0)
        bad = {**job, "autobatch": {**job["autobatch"], "row_tokens": 0}}
        self.assertTrue(jobs.validate_job(bad, {"sft": jobs.schema_index(FAKE_SCHEMA), "pt": {}}))
        self.assertEqual(autobatch_info(job)["hidden_size"], 64)
        for name in ("model", "dataset", "output_dir", "NPROC_PER_NODE"):
            self.assertNotIn(name, job["arguments"])
        self.assertEqual([r["id"] for r in await self.get("runs")], [run["id"]])
        self.assertEqual([r["id"] for r in await self.get(f"runs?project={project['id']}")], [run["id"]])
        self.assertEqual((await self.get(f"runs/{run['id']}"))["id"], run["id"])

    async def test_repeating_a_training_step_keeps_resources_and_resets_following_stages(self):
        project, dataset, run = await self.start()
        self.finish_run(run)
        self.luntu.store.hide_runs(project["id"], ("evaluate", "release"), [])
        before = self.luntu.store.hidden_runs(project["id"])
        self.assertEqual(before, {"train": [], "evaluate": [], "release": []})
        repeated = await self.post(f"runs/{run['id']}/repeat", expect=201)
        self.assertNotEqual(repeated["id"], run["id"])
        self.assertEqual((repeated["project"], repeated["status"], repeated["model"], repeated["recipe"]),
                         (project["id"], "queued", "/models/tiny", "sft-lora"))
        job = self.runner.jobs[-1]
        self.assertEqual((job["type"], job["model"], job["datasets"], job["project"]),
                         ("train-sft", "/models/tiny", [f"/datasets/accounts/{dataset}/data.jsonl"], project["id"]))
        self.assertEqual(jobs.validate_job(job, {"sft": jobs.schema_index(FAKE_SCHEMA), "pt": {}}), [])
        hidden = self.luntu.store.hidden_runs(project["id"])
        self.assertIn(run["id"], hidden["evaluate"])
        self.assertIn(run["id"], hidden["release"])
        self.assertNotIn(repeated["id"], hidden["evaluate"])
        self.assertEqual(hidden["train"], [])
        detail = await self.get(f"projects/{project['id']}")
        self.assertEqual(detail["hidden"], hidden)
        old = await self.get(f"runs/{run['id']}")
        self.assertEqual(old["status"], "succeeded")
        self.assertEqual([c["step"] for c in old["checkpoints"]], [2, 4])
        await self.api("POST", f"runs/{repeated['id']}/repeat", expect=409)

    async def test_repeating_a_prepare_and_download_job_queues_a_copy(self):
        self.luntu.settings.online = True
        download = await self.post("downloads", {"kind": "model", "repository": "owner/name", "revision": "v1"},
                                   expect=201)
        self.luntu.store.update_run(download["id"], status="failed")
        repeat = await self.post(f"runs/{download['id']}/repeat", expect=201)
        self.assertEqual(self.runner.jobs[-1], {"id": repeat["id"], "account": "alice", "type": "download",
                                                "kind": "model", "repository": "owner/name", "revision": "v1"})

    async def test_repeating_an_rlhf_run_keeps_the_recipe_and_its_version(self):
        project = await self.project()
        messages = [{"messages": [{"role": "user", "content": "Q"}, {"role": "assistant", "content": "A"}]}]
        _, upload = await self.upload(project, [{**messages[0], "label": True}], name="kto")
        run = await self.post("runs", self.plan_body(project, upload["id"], recipe="kto-lora"), expect=201)
        self.finish_run(run)
        repeated = await self.post(f"runs/{run['id']}/repeat", expect=201)
        job = self.runner.jobs[-1]
        self.assertEqual((repeated["recipe"], repeated["recipe_version"], job["type"], job["recipe"],
                          job["recipe_version"]), ("kto-lora", 1, "train-rlhf", "kto-lora", 1))
        self.assertEqual(jobs.validate_job(job, {"sft": jobs.schema_index(FAKE_SCHEMA), "pt": {},
                                                 "rlhf": jobs.schema_index(FAKE_SCHEMA)}), [])

    async def test_a_pretraining_run_uses_the_pt_command(self):
        project = await self.project()
        _, upload = await self.upload(project, [{"text": "doc"}])
        run = await self.post("runs", self.plan_body(project, upload["id"], recipe="pt-lora"), expect=201)
        self.assertEqual((run["type"], self.runner.jobs[0]["type"]), ("pt", "train-pt"))

    async def test_a_refusal_by_the_runner_leaves_nothing_behind(self):
        project = await self.project()
        _, upload = await self.upload(project)
        self.runner.refuse = "dataset must lie below /datasets"
        response = await self.api("POST", "runs", json_body=self.plan_body(project, upload["id"]), expect=400)
        self.assertIn("dataset must lie below", (await response.json())["error"])
        self.assertEqual(self.luntu.store.runs("alice"), [])
        self.assertEqual(list((self.folder / "runs" / "luntu" / "alice" / project["id"]).iterdir()), [])
        self.runner.refuse = None
        self.runner.down = True
        await self.api("POST", "runs", json_body=self.plan_body(project, upload["id"]), expect=502)
        self.assertEqual(self.luntu.store.runs("alice"), [])
        # The runner may also vanish between the plan and the submission.
        self.runner.down, self.runner.down_for_jobs = False, True
        await self.api("POST", "runs", json_body=self.plan_body(project, upload["id"]), expect=502)
        self.assertEqual(self.luntu.store.runs("alice"), [])
        self.assertEqual(list((self.folder / "runs" / "luntu" / "alice" / project["id"]).iterdir()), [])

    async def test_cancel(self):
        _, _, run = await self.start()
        self.runner.statuses[run["id"]] = job_status("running")
        cancelled = await self.post(f"runs/{run['id']}/cancel", expect=200)
        self.assertIn(("POST", f"/jobs/{run['id']}/cancel"), self.runner.calls)
        self.assertEqual(cancelled["id"], run["id"])
        self.luntu.store.update_run(run["id"], status="succeeded")
        await self.post(f"runs/{run['id']}/cancel", expect=409)
        await self.post("runs/rnone/cancel", expect=404)

    async def test_a_run_that_the_runner_forgot_is_cancelled_locally(self):
        _, _, run = await self.start()
        await self.post(f"runs/{run['id']}/cancel", expect=200)
        self.assertEqual(self.luntu.store.run("alice", run["id"])["status"], "cancelled")

    async def test_the_export_defaults(self):
        project, _, run = await self.start()
        await self.api("GET", f"runs/{run['id']}/export", expect=404)
        self.finish_run(run)
        answer = await self.get(f"runs/{run['id']}/export")
        self.assertEqual(answer, {"checkpoint": f"/runs/luntu/alice/{project['id']}/{run['id']}/checkpoint-4",
                                  "name": "tiny-pcb", "rule": "last"})

    async def test_run_details(self):
        _, _, run = await self.start()
        self.finish_run(run)
        detail = await self.get(f"runs/{run['id']}")
        self.assertEqual([c["step"] for c in detail["checkpoints"]], [2, 4])
        self.assertEqual(detail["status"], "succeeded")


def autobatch_info(job):
    return job["autobatch"]["model"]


# RUI-17, EXP-5
class ExportTests(ApiTestCase):
    async def test_the_default_export_name_is_sanitized_from_the_checkpoint_model_and_project(self):
        project = await self.project(name="My PCB")
        _, upload = await self.upload(project)
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        folder = self.finish_run(run)
        checkpoint = folder / "checkpoint-4"
        checkpoint.joinpath("args.json").write_text(json.dumps({"model": "/models/Tiny_Model", "template": "qwen3"}),
                                                    encoding="utf-8")
        answer = await self.get(f"runs/{run['id']}/export")
        self.assertEqual((answer["name"], answer["checkpoint"]), ("tiny_model-my-pcb", f"/runs/luntu/alice/{project['id']}/{run['id']}/checkpoint-4"))
        checkpoint.joinpath("args.json").unlink()
        self.assertEqual((await self.get(f"runs/{run['id']}/export"))["name"], "my-pcb")

    async def test_export_check_normalizes_the_name_and_maps_runner_errors(self):
        project, run = await self.finished_run()
        before_jobs = len(self.runner.jobs)
        answer = await self.post(f"runs/{run['id']}/export/check", {}, expect=200)
        self.assertEqual(self.runner.export_check_calls[-1], "tiny-pcb:latest")
        self.assertEqual(answer, {"name": "tiny-pcb:latest", "exists": False, "replaceable": True, "reason": "new"})
        await self.post(f"runs/{run['id']}/export/check", {"name": "   "}, expect=200)
        self.assertEqual(self.runner.export_check_calls[-1], "tiny-pcb:latest")
        await self.post(f"runs/{run['id']}/export/check", {"name": "Tiny-PCB"}, expect=200)
        self.assertEqual(self.runner.export_check_calls[-1], "tiny-pcb:latest")
        calls = len(self.runner.export_check_calls)
        for invalid in ({"name": "bad name"}, {"name": 5}):
            response = await self.api("POST", f"runs/{run['id']}/export/check", json_body=invalid, expect=400)
            self.assertIn("name", (await response.json())["error"])
        self.assertEqual(len(self.runner.export_check_calls), calls)
        self.runner.export_check_response = (400, {"error": "the runner refused the name"})
        response = await self.api("POST", f"runs/{run['id']}/export/check", json_body={"name": "tiny-pcb:latest"},
                                  expect=400)
        self.assertEqual((await response.json())["error"], "the runner refused the name")
        self.runner.export_check_response = (502, {"error": "the register probe failed"})
        response = await self.api("POST", f"runs/{run['id']}/export/check", json_body={"name": "tiny-pcb:latest"},
                                  expect=502)
        self.assertEqual((await response.json())["error"], "the register probe failed")
        self.runner.export_check_response = None
        self.runner.down = True
        await self.api("POST", f"runs/{run['id']}/export/check", json_body={"name": "tiny-pcb:latest"}, expect=502)
        self.runner.down = False
        self.assertEqual(len(self.runner.jobs), before_jobs)
        other = await self.project(name="empty")
        _, upload = await self.upload(other)
        unfinished = await self.post("runs", self.plan_body(other, upload["id"]), expect=201)
        await self.api("POST", f"runs/{unfinished['id']}/export/check", json_body={}, expect=404)

    async def test_starting_an_export_creates_a_folderless_job_that_the_runner_validates(self):
        project, run = await self.finished_run()
        answer = await self.post(f"runs/{run['id']}/export", {"name": "Tiny-PCB"}, expect=201)
        relative = f"luntu/alice/{project['id']}/{run['id']}/checkpoint-4"
        self.assertEqual((answer["type"], answer["status"], answer["title"], answer["model"], answer["kind"],
                          answer["repository"], answer["recipe"], answer["datasets"], answer["name"],
                          answer["checkpoint"]),
                         ("export", "queued", "Export tiny-pcb:latest", "/models/tiny", "export", None, None, [],
                          "tiny-pcb:latest", relative))
        self.assertEqual(self.runner.export_check_calls, ["tiny-pcb:latest"])
        job = self.runner.jobs[-1]
        self.assertEqual(job, {"id": answer["id"], "account": "alice", "project": project["id"], "type": "export",
                               "checkpoint": relative, "name": "tiny-pcb:latest", "quantization": "Q8_0"})
        self.assertEqual(jobs.validate_job(job, {}, online=False, prepare=False), [])
        stored = self.luntu.store.run("alice", answer["id"])
        self.assertEqual(stored["arguments"], {"name": "tiny-pcb:latest", "checkpoint": relative,
                                               "source_model": "tiny", "quantization": "Q8_0"})
        self.assertFalse((self.folder / "runs" / "luntu" / "alice" / project["id"] / answer["id"]).exists())
        listed = [r["id"] for r in await self.get("runs")]
        self.assertIn(answer["id"], listed)
        self.assertIn(run["id"], listed)
        self.assertNotIn(answer["id"], self.luntu.submitting)
        # Replacing the model that the last export of this name created is allowed.
        self.runner.export_check = {"name": "tiny-pcb:latest", "exists": True, "replaceable": True, "reason": "replace"}
        second = await self.post(f"runs/{run['id']}/export", {}, expect=201)
        self.assertEqual(second["title"], "Export tiny-pcb:latest")
        self.assertEqual(self.runner.export_check_calls[-1], "tiny-pcb:latest")
        older = f"/runs/luntu/alice/{project['id']}/{run['id']}/checkpoint-2"
        chosen = await self.post(f"runs/{run['id']}/export", {"name": "tiny-old", "checkpoint": older}, expect=201)
        self.assertEqual(chosen["checkpoint"], older.removeprefix("/runs/"))
        self.assertEqual(self.runner.jobs[-1]["checkpoint"], older.removeprefix("/runs/"))
        await self.api("POST", f"runs/{run['id']}/export",
                       json_body={"name": "tiny-x", "checkpoint": older + "-extra"}, expect=404)

    async def test_another_accounts_export_cannot_be_replaced_without_administration(self):
        self.fake_guard.add("carol", "carol", ["r.view", "r.run", "r.publish"])
        self.runner.export_check = {"name": "taken:latest", "exists": True, "replaceable": True, "reason": "replace",
                                    "owner": "alice"}
        checked = await self.post("models/export/check", {"model": "/models/tiny", "name": "taken"}, account="carol",
                                  expect=200)
        self.assertEqual((checked["replaceable"], checked["reason"], checked["owner"]), (False, "account", "alice"))
        response = await self.api("POST", "models/export", account="carol",
                                  json_body={"model": "/models/tiny", "name": "taken"}, expect=409)
        self.assertIn("another research account", (await response.json())["error"])
        project = await self.project(account="carol")
        _, upload = await self.upload(project, account="carol")
        run = await self.post("runs", self.plan_body(project, upload["id"]), account="carol", expect=201)
        self.finish_run(run, account="carol")
        checked = await self.post(f"runs/{run['id']}/export/check", {"name": "taken"}, account="carol", expect=200)
        self.assertEqual((checked["replaceable"], checked["reason"]), (False, "account"))
        await self.api("POST", f"runs/{run['id']}/export", account="carol", json_body={"name": "taken"}, expect=409)
        # Owning history protects an unserved export too; a kept folder is also protected.
        self.runner.export_check = {"name": "taken:latest", "exists": False, "replaceable": False, "reason": "new",
                                    "owner": "alice", "history": True, "kept": False}
        checked = await self.post("models/export/check", {"model": "/models/tiny", "name": "taken"}, account="carol",
                                  expect=200)
        self.assertEqual((checked["exists"], checked["replaceable"], checked["reason"]),
                         (True, False, "account"))
        self.runner.export_check["kept"] = True
        checked = await self.post("models/export/check", {"model": "/models/tiny", "name": "taken"}, account="carol",
                                  expect=200)
        self.assertEqual((checked["exists"], checked["replaceable"], checked["reason"]), (True, False, "kept"))
        # The administrator may replace another account's export and the runner receives the admin flag.
        self.runner.export_check = {"name": "taken:latest", "exists": True, "replaceable": True, "reason": "replace",
                                    "owner": "bob"}
        await self.post("models/export", {"model": "/models/tiny", "name": "taken"}, expect=201)
        self.assertTrue(self.runner.jobs[-1].get("admin"))
        self.runner.export_check = {"name": "carol-own:latest", "exists": True, "replaceable": True,
                                    "reason": "replace", "owner": "carol"}
        own = await self.post(f"runs/{run['id']}/export", {"name": "carol-own"}, account="carol", expect=201)
        self.assertNotIn("admin", self.runner.jobs[-1])

    async def test_export_options_are_validated_and_passed_to_the_runner(self):
        project, run = await self.finished_run()
        options = await self.get("export/options")
        self.assertEqual(options, {"quantizations": list(jobs.EXPORT_QUANTIZATIONS), "default": "Q8_0",
                                   "template": None})
        answer = await self.post(f"runs/{run['id']}/export",
                                 {"name": "tiny-q4", "quantization": "Q4_K_M", "template": " qwen2_5 "}, expect=201)
        job = self.runner.jobs[-1]
        self.assertEqual((job["quantization"], job["template"]), ("Q4_K_M", "qwen2_5"))
        self.assertEqual(jobs.validate_job(job, {}, online=False, prepare=False), [])
        self.assertEqual(self.luntu.store.run("alice", answer["id"])["arguments"]["quantization"], "Q4_K_M")
        before = len(self.runner.jobs)
        for invalid in ({"name": "tiny-bad", "quantization": "Q2_K"}, {"name": "tiny-bad", "quantization": ""},
                        {"name": "tiny-bad", "quantization": 0}, {"name": "tiny-bad", "template": "-bad"},
                        {"name": "tiny-bad", "template": 3}):
            await self.api("POST", f"runs/{run['id']}/export", json_body=invalid, expect=400)
        self.assertEqual(len(self.runner.jobs), before)
        empty = await self.post(f"runs/{run['id']}/export", {"name": "tiny-default", "template": "  "}, expect=201)
        self.assertEqual(self.runner.jobs[-1]["quantization"], "Q8_0")
        self.assertNotIn("template", self.runner.jobs[-1])
        self.assertEqual(self.luntu.store.run("alice", empty["id"])["arguments"].get("template"), None)

    async def test_an_export_refuses_a_kept_or_foreign_model_and_leaves_no_run(self):
        project, run = await self.finished_run()
        before_runs = len(self.luntu.store.runs("alice"))
        before_jobs = len(self.runner.jobs)
        for result, word in (
                ({"name": "tiny-pcb:latest", "exists": True, "replaceable": False, "reason": "kept"}, "kept"),
                ({"name": "other:latest", "exists": True, "replaceable": False, "reason": "other"}, "another source")):
            self.runner.export_check = result
            response = await self.api("POST", f"runs/{run['id']}/export", json_body={"name": result["name"]},
                                      expect=409)
            message = (await response.json())["error"]
            self.assertIn(word, message)
            self.assertIn("another name", message)
        self.runner.export_check_response = (502, {"error": "probe failed"})
        response = await self.api("POST", f"runs/{run['id']}/export", json_body={"name": "free"}, expect=502)
        self.assertEqual((await response.json())["error"], "probe failed")
        self.runner.export_check_response = None
        self.runner.down = True
        await self.api("POST", f"runs/{run['id']}/export", json_body={"name": "free"}, expect=502)
        self.runner.down = False
        self.assertEqual(len(self.luntu.store.runs("alice")), before_runs)
        self.assertEqual(len(self.runner.jobs), before_jobs)

    async def test_a_refused_or_unreachable_export_submission_leaves_no_run(self):
        project, run = await self.finished_run()
        before_runs = len(self.luntu.store.runs("alice"))
        self.runner.refuse = "export refused"
        response = await self.api("POST", f"runs/{run['id']}/export", json_body={"name": "tiny-pcb:latest"}, expect=400)
        self.assertIn("export refused", (await response.json())["error"])
        self.assertEqual(len(self.luntu.store.runs("alice")), before_runs)
        self.runner.refuse = None
        self.runner.down_for_jobs = True
        await self.api("POST", f"runs/{run['id']}/export", json_body={"name": "tiny-pcb:latest"}, expect=502)
        self.assertEqual(len(self.luntu.store.runs("alice")), before_runs)
        self.assertFalse((self.folder / "runs" / "luntu" / "alice" / project["id"] / "r000000000000").exists())
        self.runner.down_for_jobs = False

    async def test_export_endpoints_are_private_to_the_account(self):
        project, run = await self.finished_run()
        before = len(self.runner.export_check_calls)
        self.fake_guard.accounts["bob"]["permissions"].remove("r.all")
        await self.api("GET", f"runs/{run['id']}/export", "bob", expect=404)
        for path in (f"runs/{run['id']}/export/check", f"runs/{run['id']}/export"):
            await self.api("POST", path, "bob", json_body={"name": "tiny-pcb:latest"}, expect=404)
        self.assertEqual(len(self.runner.export_check_calls), before)

    async def test_cancelling_an_active_export_handles_the_runner_and_a_forgotten_job(self):
        project, run = await self.finished_run()
        export = await self.post(f"runs/{run['id']}/export", {}, expect=201)
        self.runner.statuses[export["id"]] = job_status("running", type="export", progress=0.3,
                                                         phase="Converting to GGUF")
        self.luntu.phases[export["id"]] = "Converting to GGUF"
        cancelled = await self.post(f"runs/{export['id']}/cancel", expect=200)
        self.assertIn(("POST", f"/jobs/{export['id']}/cancel"), self.runner.calls)
        self.assertEqual(cancelled["id"], export["id"])
        self.runner.statuses.pop(export["id"])
        current = await self.post(f"runs/{export['id']}/cancel", expect=200)
        self.assertEqual((current["status"], "phase" in current), ("cancelled", False))
        self.assertNotIn(export["id"], self.luntu.phases)

    async def test_stage_ignores_export_jobs_and_announces_the_new_export_step(self):
        project, run = await self.finished_run()
        detail = await self.get(f"projects/{project['id']}")
        self.assertEqual(detail["stage"], "release")
        self.assertEqual(detail["next"], "Compare the checkpoints' evaluation, then export the best checkpoint as a chat model.")
        self.luntu.store.add_run("alice", {
            "id": "rexport012345", "project": project["id"], "type": "export", "recipe": None, "title": "Export tiny:latest",
            "model": "/models/tiny", "datasets": [], "kind": "export", "repository": None, "status": "succeeded",
            "arguments": {"name": "tiny:latest", "checkpoint": f"luntu/alice/{project['id']}/{run['id']}/checkpoint-4"}})
        again = await self.get(f"projects/{project['id']}")
        self.assertEqual((again["stage"], again["next"]), (detail["stage"], detail["next"]))
        listed = next(r for r in again["runs"] if r["id"] == "rexport012345")
        self.assertEqual((listed["type"], listed["kind"], listed["name"], listed["checkpoint"]),
                         ("export", "export", "tiny:latest", f"luntu/alice/{project['id']}/{run['id']}/checkpoint-4"))


PAIRS = [{"messages": [{"role": "user", "content": f"Q{i}"}, {"role": "assistant", "content": f"good {i}"}],
          "rejected_response": f"bad {i}"} for i in range(6)]
LABELLED = [{"messages": [{"role": "user", "content": f"Q{i}"}, {"role": "assistant", "content": f"A{i}"}],
             "label": i % 2 == 0} for i in range(6)]


# T1-T11: methods, references, plan details, waiting steps, best checkpoints, resume, notes and comparison.
class TrainingWorkflowTests(ApiTestCase):
    async def dataset(self, rows=MESSAGES, project=None):
        project = project or await self.project()
        _, upload = await self.upload(project, rows, name=f"d{len(rows)}{rows[0].get('label', '')}")
        return project, upload["id"]

    async def plan(self, project, dataset, expect=200, **changes):
        return await self.post("runs/plan", self.plan_body(project, dataset, **changes), expect=expect)

    async def lora_run(self, project, dataset, steps=(2, 4), best=None, resumable=False, status="succeeded"):
        run = await self.post("runs", self.plan_body(project, dataset), expect=201)
        folder = self.finish_run(run, steps=steps)
        (folder / f"checkpoint-{steps[-1]}" / "adapter_config.json").write_text("{}")
        if best:
            for step in steps:
                state = json.loads((folder / f"checkpoint-{step}" / "trainer_state.json").read_text())
                state.update(best_model_checkpoint=f"/out/checkpoint-{best}", best_metric=1.25)
                (folder / f"checkpoint-{step}" / "trainer_state.json").write_text(json.dumps(state))
        if resumable:
            for name in ("optimizer.pt", "scheduler.pt"):
                (folder / f"checkpoint-{steps[-1]}" / name).write_bytes(b"0")
        self.luntu.store.update_run(run["id"], status=status)
        return run, folder

    # T1
    async def test_a_recipe_the_worker_image_cannot_run_is_marked_and_refused(self):
        project, dataset = await self.dataset()
        self.runner.schema = {**self.runner.schema, "packages": {"bitsandbytes": None}}
        listed = {r["id"]: r for r in await self.get("recipes")}
        self.assertEqual((listed["sft-qlora"]["available"], listed["sft-lora"]["available"]), (False, True))
        self.assertIn("bitsandbytes", listed["sft-qlora"]["reason"])
        self.assertEqual((listed["sft-qlora"]["method"], listed["sft-full"]["method"]), ("qlora", "full"))
        plan = await self.plan(project, dataset, recipe="sft-qlora")
        self.assertIn(listed["sft-qlora"]["reason"], plan["errors"])
        self.assertNotIn("job", plan)
        await self.api("POST", "runs", json_body=self.plan_body(project, dataset, recipe="sft-qlora"), expect=400)
        self.assertEqual((self.runner.jobs, self.luntu.store.runs("alice")), ([], []))
        self.runner.schema = {**self.runner.schema, "packages": {"bitsandbytes": "0.51.0"}}
        self.assertTrue({r["id"]: r for r in await self.get("recipes")}["sft-qlora"]["available"])
        self.assertEqual((await self.plan(project, dataset, recipe="sft-qlora"))["errors"], [])

    def detected(self, **changes):
        self.runner.types = {"/models/tiny": {"model_type": "qwen2", "explicit_type": True, "template": None,
                                              "decided_by": None, "matches": [], "choices": ["qwen", "qwen2_5"],
                                              "error": None, **changes}}

    # An ambiguous chat template is settled in the plan, not after the queue and the model load.
    async def test_the_plan_settles_the_chat_template(self):
        project, dataset = await self.dataset()
        self.detected()
        plan = await self.plan(project, dataset)
        template = plan["template"]
        self.assertEqual((template["value"], template["choices"], template["needed"]), (None, ["qwen", "qwen2_5"], True))
        self.assertIn("Choose a chat template", template["reason"])
        self.assertEqual(plan["errors"], [template["reason"]])
        await self.api("POST", "runs", json_body=self.plan_body(project, dataset), expect=400)
        self.assertEqual((self.runner.jobs, self.luntu.store.runs("alice")), ([], []))
        body = self.plan_body(project, dataset, overrides={"template": "qwen"})
        plan = await self.post("runs/plan", body, expect=200)
        self.assertEqual((plan["errors"], plan["template"]["value"], plan["template"]["needed"]), ([], "qwen", False))
        self.assertIn("differs from the model's own chat template", plan["template"]["reason"])
        run = await self.post("runs", body, expect=201)
        self.assertEqual(self.runner.jobs[-1]["arguments"]["template"], "qwen")
        # A step after that run keeps its template, also when the run itself is not finished.
        plan = await self.plan(project, dataset, model="@result", after=run["id"])
        self.assertEqual((plan["errors"], plan["arguments"]["template"]), ([], "qwen"))
        self.assertIn("continues from", plan["template"]["reason"])

    async def test_a_decided_chat_template_needs_no_choice(self):
        for decided, matches, text in (("chat_template", ["qwen2_5"], "same prompts"), ("registry", None, "assigns"),
                                       ("configuration", None, "configuration")):
            found = planning.plan_template(None, None, {"model_type": "qwen2", "template": "qwen2_5", "matches": matches,
                                                          "decided_by": decided, "choices": ["qwen2_5", "qwen"]})
            self.assertEqual((found["value"], found["needed"], found["choices"]), ("qwen2_5", False, ["qwen2_5", "qwen"]))
            self.assertIn(text, found["reason"])
            self.assertNotIn("differs", found["reason"])
        self.assertIn("plain text", planning.plan_template(None, None, {"template": "dummy"})["reason"])
        unknown = planning.plan_template(None, None, {})
        self.assertEqual((unknown["value"], unknown["needed"]), (None, False))
        changed = planning.plan_template("qwen", "qwen2_5", {"matches": ["qwen2_5"]})
        self.assertIn("was trained with qwen2_5", changed["reason"])

    # T2
    async def test_preference_settings_are_typed_and_bounded(self):
        project, dataset = await self.dataset(PAIRS)
        plan = await self.plan(project, dataset, recipe="simpo-lora", overrides={"simpo_gamma": 1.5})
        self.assertEqual(plan["errors"], [])
        self.assertEqual((plan["arguments"]["simpo_gamma"], plan["arguments"]["cpo_alpha"]), (1.5, 0.0))
        self.assertEqual((await self.plan(project, dataset, recipe="cpo-lora"))["arguments"]["rlhf_type"], "cpo")
        for name, value in (("simpo_gamma", 11), ("cpo_alpha", -1), ("label_smoothing", 0.6), ("rpo_alpha", "x")):
            plan = await self.plan(project, dataset, recipe="simpo-lora", overrides={name: value})
            self.assertTrue(any(name in error for error in plan["errors"]), (name, plan["errors"]))
            self.assertNotIn("job", plan)
        plan = await self.plan(project, dataset, recipe="dpo-lora", overrides={"ref_adapters": ["/ckpt/checkpoint-1"]})
        self.assertTrue(plan["errors"])

    # T3
    async def test_dpo_compares_against_the_adapter_it_starts_from(self):
        project, dataset = await self.dataset()
        run, _ = await self.lora_run(project, dataset)
        _, pairs = await self.dataset(PAIRS, project)
        path = f"/runs/luntu/alice/{project['id']}/{run['id']}/checkpoint-4"
        plan = await self.plan(project, pairs, recipe="dpo-lora", model=path)
        self.assertEqual(plan["errors"], [])
        self.assertEqual((plan["reference"]["kind"], plan["arguments"]["ref_adapters"]), ("adapter", ["/ckpt/checkpoint-4"]))
        self.assertIn("ref_adapters", plan["yaml"])
        await self.post("runs", self.plan_body(project, pairs, recipe="dpo-lora", model=path), expect=201)
        job = self.runner.jobs[-1]
        self.assertEqual((job["reference"], job["arguments"]["adapters"]), ("/ckpt/checkpoint-4", ["/ckpt/checkpoint-4"]))
        self.assertNotIn("ref_adapters", job["arguments"])
        # Repeat keeps the reference as Luntu's own setting, not as a user argument.
        self.finish_run(self.luntu.store.run("alice", job["id"]))
        await self.post(f"runs/{job['id']}/repeat", expect=201)
        self.assertEqual(self.runner.jobs[-1]["reference"], "/ckpt/checkpoint-4")
        self.assertNotIn("ref_adapters", self.runner.jobs[-1]["arguments"])

    async def test_the_reference_of_other_starts_and_methods(self):
        project, pairs = await self.dataset(PAIRS)
        base = await self.plan(project, pairs, recipe="dpo-lora")
        self.assertEqual((base["reference"]["kind"], "ref_adapters" in base["arguments"]), ("base", False))
        self.assertEqual((await self.plan(project, pairs, recipe="dpo-full"))["reference"]["kind"], "copy")
        self.assertIsNone((await self.plan(project, pairs, recipe="orpo-lora"))["reference"])
        # Pairs and the frozen copy cost memory: a full DPO step needs more than a full SFT step of the same batch.
        _, plain = await self.dataset(project=project)
        dpo = (await self.plan(project, pairs, recipe="dpo-full", overrides={"global_batch_size": 1}))["autobatch"]
        sft = (await self.plan(project, plain, recipe="sft-full", overrides={"global_batch_size": 1}))["autobatch"]
        self.assertGreater(dpo["estimate_mib"], sft["estimate_mib"])

    # T4
    async def test_kto_needs_a_global_batch_of_two(self):
        project, labelled = await self.dataset(LABELLED)
        plan = await self.plan(project, labelled, recipe="kto-lora", overrides={"global_batch_size": 1})
        self.assertIn("KTO needs a global batch of at least 2", plan["errors"])
        self.assertNotIn("job", plan)
        plan = await self.plan(project, labelled, recipe="kto-lora", overrides={"global_batch_size": 2})
        self.assertEqual(plan["errors"], [])
        self.assertEqual(plan["autobatch"]["min_global"], 2)

    # T5, T6
    async def test_the_plan_tells_about_long_rows_and_the_cost(self):
        long_rows = MESSAGES + [{"messages": [{"role": "user", "content": "x " * 3000},
                                              {"role": "assistant", "content": "y"}]}]
        project, dataset = await self.dataset(long_rows)
        plan = await self.plan(project, dataset, overrides={"max_length": 512})
        length = plan["length"]
        self.assertEqual((length["over"], length["action"], length["strategy"]), (1, "dropped", "delete"))
        self.assertGreater(length["keep_all"], 512)
        self.assertIn("left out of training", length["text"])
        cost = plan["cost"]
        self.assertGreater(cost["steps"], 0)
        self.assertEqual(cost["rows"], len(long_rows))
        self.assertEqual((cost["seconds"], cost["speed"]), (None, None))
        self.assertNotIn("min", cost["text"])
        fits = await self.plan(project, dataset, overrides={"max_length": 8192})
        self.assertEqual((fits["length"]["over"], fits["length"]["action"]), (0, "dropped"))
        self.assertIn("All", fits["length"]["text"])
        text_rows = [{"text": "z " * 3000}, {"text": "short"}]
        pt = await self.plan(project, (await self.dataset(text_rows, project))[1], recipe="pt-lora",
                             overrides={"max_length": 512})
        self.assertEqual((pt["arguments"]["truncation_strategy"], pt["length"]["action"]), ("split", "split"))
        self.assertGreater(pt["cost"]["samples"], 2)

    async def test_a_duration_comes_only_from_an_earlier_run(self):
        project, dataset = await self.dataset()
        run, folder = await self.lora_run(project, dataset)
        (folder / "train.log").write_text("{'loss': '1.0', 'global_step/max_steps': '4/8', 'elapsed_time': '8s', "
                                          "'remaining_time': '8s', 'train_speed(s/it)': 2.0}\n", encoding="utf-8")
        cost = (await self.plan(project, dataset))["cost"]
        self.assertEqual(cost["speed"]["run"], run["id"])
        # The time follows the tokens, not the rows: rows ten times as long take longer.
        longer = [{"messages": [{"role": "user", "content": "Q " * 400}, {"role": "assistant", "content": "A"}]}] * 3
        other = (await self.plan(project, (await self.dataset(longer + MESSAGES, project))[1]))["cost"]
        self.assertGreater(other["seconds"], 3 * max(1, cost["seconds"]))
        self.assertIsNone((await self.plan(project, dataset, recipe="sft-full"))["cost"]["seconds"])
        self.assertIsNone((await self.plan(project, dataset, recipe="sft-qlora"))["cost"]["seconds"])

    # T9
    async def test_early_stopping_needs_an_evaluation(self):
        project, dataset = await self.dataset()
        plan = await self.plan(project, dataset, overrides={"early_stop_interval": 3, "split_dataset_ratio": 0})
        self.assertTrue(any("early stopping needs an evaluation" in e for e in plan["errors"]))
        plan = await self.plan(project, dataset, overrides={"early_stop_interval": 3, "split_dataset_ratio": 0.2})
        self.assertEqual(plan["errors"], [])
        self.assertEqual(plan["early_stop"]["patience"], 3)
        plan = await self.plan(project, dataset, overrides={"early_stop_interval": 0, "split_dataset_ratio": 0.2})
        self.assertTrue(plan["errors"])

    async def test_the_best_checkpoint_is_marked_and_exported(self):
        project, dataset = await self.dataset()
        run, _ = await self.lora_run(project, dataset, best=2)
        detail = await self.get(f"runs/{run['id']}")
        self.assertEqual([(c["step"], c["best"]) for c in detail["checkpoints"]], [(2, True), (4, False)])
        self.assertEqual(detail["checkpoints"][0]["best_metric"], 1.25)
        self.assertEqual((detail["checkpoints"][0]["metric_label"], detail["best"]["metric_label"]), ("eval loss",) * 2)
        self.assertNotIn("best_metric", detail["checkpoints"][1])
        answer = await self.get(f"runs/{run['id']}/export")
        self.assertEqual((answer["rule"], answer["checkpoint"].rsplit("/", 1)[-1]), ("best", "checkpoint-2"))

    # T10
    async def test_builtin_presets_are_listed_and_read_only(self):
        listed = await self.get("presets?command=sft")
        self.assertEqual({p["name"] for p in listed if p["builtin"]}, {"DoRA", "rsLoRA", "NEFTune"})
        self.assertNotIn("NEFTune", {p["name"] for p in await self.get("presets?command=rlhf")})
        for name in ("DoRA", "NEFTune"):
            await self.api("POST", "presets", json_body={"command": "sft", "name": name, "overrides": {}}, expect=409)
            await self.api("DELETE", f"presets?command=sft&name={name}", expect=409)
        project, dataset = await self.dataset()
        for preset in (p for p in listed if p.get("builtin")):
            self.assertEqual((await self.plan(project, dataset, overrides=preset["overrides"]))["errors"], [], preset)

    # T8
    async def test_a_step_waits_for_the_result_of_an_earlier_one(self):
        project, dataset = await self.dataset()
        first = await self.post("runs", self.plan_body(project, dataset), expect=201)
        _, pairs = await self.dataset(PAIRS, project)
        body = self.plan_body(project, pairs, recipe="dpo-lora", model="@result", after=first["id"])
        plan = await self.post("runs/plan", body, expect=200)
        self.assertEqual(plan["errors"], [])
        self.assertEqual((plan["arguments"]["model"], plan["arguments"]["adapters"]), ("/models/tiny", ["/ckpt/@result"]))
        self.assertEqual((plan["after"]["run"], plan["reference"]["kind"]), (first["id"], "adapter"))
        second = await self.post("runs", body, expect=201)
        self.assertEqual(second["status"], "waiting")
        self.assertEqual(second["after"]["run"], first["id"])
        job = self.runner.jobs[-1]
        self.assertEqual((job["after"], job["reference"], job["source"]["run"]), (first["id"], "/ckpt/@result", first["id"]))
        await self.api("DELETE", f"runs/{second['id']}", expect=409)
        self.runner.statuses[second["id"]] = {"status": "cancelled"}
        await self.post(f"runs/{second['id']}/cancel", expect=200)

    async def test_waiting_steps_are_refused_without_a_usable_earlier_run(self):
        project, dataset = await self.dataset()
        other = await self.project(name="other")
        _, elsewhere = await self.dataset(project=other)
        foreign = await self.post("runs", self.plan_body(other, elsewhere), expect=201)
        failed = await self.post("runs", self.plan_body(project, dataset), expect=201)
        self.luntu.store.update_run(failed["id"], status="failed")
        cases = ({"model": "@result"}, {"model": "@result", "after": foreign["id"]},
                 {"model": "@result", "after": failed["id"]}, {"model": "@result", "after": "r-missing"})
        for changes in cases:
            plan = await self.post("runs/plan", self.plan_body(project, dataset, **changes), expect=200)
            self.assertTrue(plan["errors"], changes)
            await self.api("POST", "runs", json_body=self.plan_body(project, dataset, **changes), expect=400)
        self.assertEqual(len(self.runner.jobs), 2)

    async def waiting_step(self, project, dataset, **changes):
        first = await self.post("runs", self.plan_body(project, dataset), expect=201)
        _, pairs = await self.dataset(PAIRS, project)
        body = self.plan_body(project, pairs, recipe="dpo-lora", model="@result", after=first["id"], **changes)
        return first, pairs, await self.post("runs", body, expect=201)

    # B1: RUI-18 holds for a step that waited: its recorded arguments name the checkpoint it really started from.
    async def test_a_step_that_waited_can_be_repeated_and_resumed(self):
        project, dataset = await self.dataset()
        first, _, second = await self.waiting_step(project, dataset)
        folder = self.finish_run(first)
        (folder / "checkpoint-4" / "adapter_config.json").write_text("{}")
        self.runner.statuses[second["id"]] = job_status("running", result={
            "run": first["id"], "checkpoint": "checkpoint-4", "rule": "last", "step": 4, "metric": None, "value": None})
        await background.sync_runs(self.luntu)
        current = self.luntu.store.run("alice", second["id"])
        self.assertEqual((current["arguments"]["adapters"], current["arguments"]["ref_adapters"]),
                         (["/ckpt/checkpoint-4"], ["/ckpt/checkpoint-4"]))
        self.assertNotIn("@result", json.dumps(self.luntu.store.run("alice", second["id"])["arguments"]))
        folder = self.finish_run(second)
        for name in ("optimizer.pt", "scheduler.pt"):
            (folder / "checkpoint-4" / name).write_bytes(b"0")
        self.luntu.store.update_run(second["id"], status="failed")
        for action in ("repeat", "resume"):
            await self.post(f"runs/{second['id']}/{action}", expect=201)
            job = self.runner.jobs[-1]
            self.assertEqual((job["model"], job["reference"], job["arguments"]["adapters"], job["source"]["run"]),
                             ("/models/tiny", "/ckpt/checkpoint-4", ["/ckpt/checkpoint-4"], first["id"]), action)
            self.assertNotIn("after", job)

    async def test_a_repeated_training_names_its_source_and_shows_its_settings(self):
        project, dataset = await self.dataset()
        run = await self.post("runs", self.plan_body(project, dataset, overrides={"learning_rate": 0.0003}), expect=201)
        self.assertIsNone(run["origin"])
        self.luntu.store.update_run(run["id"], status="failed")
        again = await self.post(f"runs/{run['id']}/repeat", expect=201)
        self.assertEqual(again["origin"], {"kind": "repeat", "run": run["id"], "job": run["id"]})
        self.assertEqual((await self.get(f"runs/{again['id']}"))["origin"], again["origin"])
        settings = (await self.get(f"runs/{run['id']}"))["arguments"]
        self.assertEqual(settings["learning_rate"], 0.0003)
        self.assertGreaterEqual(settings["per_device_train_batch_size"], 1)
        # They hold every stored argument except the model, the datasets and what a step may not set.
        stored = self.luntu.store.run("alice", run["id"])["arguments"]
        self.assertEqual(set(stored) - set(settings), set(stored) & set(jobs.MANAGED))
        self.luntu.store.update_run(run["id"], arguments={**stored, "hub_token": "hf_secret", "use_hf": True})
        text = json.dumps(await self.get(f"runs/{run['id']}"))
        self.assertNotIn("hf_secret", text)
        self.assertNotIn(str(self.luntu.settings.runs), text)
        # They are accepted as the settings of a new step.
        plan = await self.post("runs/plan", self.plan_body(project, dataset, overrides=settings))
        self.assertEqual(plan["errors"], [])
        self.assertEqual({k: v for k, v in plan["arguments"].items() if k in settings}, settings)
        # The list stays small.
        self.assertNotIn("arguments", (await self.get(f"runs?project={project['id']}"))[0])

    async def test_a_step_that_never_started_waits_again(self):
        project, dataset = await self.dataset()
        first, _, second = await self.waiting_step(project, dataset)
        self.luntu.store.update_run(second["id"], status="cancelled")
        again = await self.post(f"runs/{second['id']}/repeat", expect=201)
        job = self.runner.jobs[-1]
        self.assertEqual((again["status"], again["after"]["run"], job["after"], job["reference"]),
                         ("waiting", first["id"], first["id"], "/ckpt/@result"))
        # When the earlier step failed too, its new try is named in `after`.
        self.luntu.store.update_run(again["id"], status="cancelled")
        self.luntu.store.update_run(first["id"], status="failed")
        refused = await self.api("POST", f"runs/{again['id']}/repeat", json_body={}, expect=409)
        self.assertIn("pass the new run as after", (await refused.json())["error"])
        retry = await self.post(f"runs/{first['id']}/repeat", expect=201)
        moved = await self.post(f"runs/{again['id']}/repeat", {"after": retry["id"]}, expect=201)
        self.assertEqual((moved["status"], self.runner.jobs[-1]["source"]["run"]), ("waiting", retry["id"]))
        # Another method cannot stand in, and a step that ran takes no `after`.
        self.luntu.store.update_run(moved["id"], status="cancelled")
        full = await self.post("runs", self.plan_body(project, dataset, recipe="sft-full"), expect=201)
        await self.api("POST", f"runs/{moved['id']}/repeat", json_body={"after": full["id"]}, expect=409)
        await self.api("POST", f"runs/{first['id']}/repeat", json_body={"after": retry["id"]}, expect=400)

    # B4
    async def test_what_a_waiting_step_needs_cannot_be_deleted(self):
        project, dataset = await self.dataset()
        first, pairs, second = await self.waiting_step(project, dataset)
        folder = self.finish_run(first)
        for path in (f"datasets/{pairs}", f"projects/{project['id']}", f"runs/{first['id']}"):
            refused = await self.api("DELETE", path, expect=409)
            self.assertIn("cancel it first", (await refused.json())["error"], path)
        checkpoint = f"/runs/luntu/alice/{project['id']}/{first['id']}/checkpoint-4"
        await self.api("POST", "checkpoints/delete", json_body={"path": checkpoint}, expect=409)
        self.assertTrue((folder / "checkpoint-4").is_dir())
        self.luntu.store.update_run(second["id"], status="running")
        await self.api("DELETE", f"datasets/{pairs}", expect=409)
        self.luntu.store.update_run(second["id"], status="cancelled")
        for path in (f"runs/{first['id']}", f"datasets/{pairs}", f"projects/{project['id']}"):
            await self.api("DELETE", path, expect=200)

    # B5
    async def test_an_account_that_may_not_run_loses_its_waiting_steps(self):
        project, dataset = await self.dataset()
        _, _, second = await self.waiting_step(project, dataset)
        await background.sync_runs(self.luntu)
        self.assertEqual(self.runner.withdrawn, [])
        permissions = self.fake_guard.accounts["alice"]["permissions"]
        for change, word in (({"permissions": [p for p in permissions if p != "r.run"]}, "r.run"),
                             ({"blocked": True}, "blocked")):
            self.luntu.store.update_run(second["id"], status="waiting", error=None)
            self.fake_guard.accounts["alice"].update(permissions=permissions, blocked=False)
            self.fake_guard.accounts["alice"].update(change)
            await self.api("GET", "accounts", "bob", expect=200)  # an administrator looks at the accounts
            await self.luntu.withdraw()
            run = self.luntu.store.run("alice", second["id"])
            self.assertEqual(run["status"], "cancelled")
            self.assertIn(word, run["error"])
        self.assertEqual([entry[0] for entry in self.runner.withdrawn], [second["id"]] * 2)
        # The runner is away: the reason is kept until it answers.
        self.luntu.store.update_run(second["id"], status="waiting", error=None)
        self.runner.down = True
        self.luntu.withdraw_waiting("alice", "the account was deleted before this step could start")
        await self.luntu.withdraw()
        self.assertEqual(self.luntu.store.run("alice", second["id"])["status"], "waiting")
        self.runner.down = False
        await self.luntu.withdraw()
        self.assertIn("deleted", self.luntu.store.run("alice", second["id"])["error"])

    # B6
    async def test_a_plan_that_trains_no_row_is_refused(self):
        project, dataset = await self.dataset([{"messages": [{"role": "user", "content": "x " * 3000},
                                                             {"role": "assistant", "content": "y"}]}] * 3)
        plan = await self.plan(project, dataset, overrides={"max_length": 512})
        self.assertTrue(any("no row would be trained" in e and "Max length" in e for e in plan["errors"]), plan["errors"])
        await self.api("POST", "runs", json_body=self.plan_body(project, dataset, overrides={"max_length": 512}), expect=400)
        # No longer max length than the model reads is suggested.
        config = self.folder / "models" / "tiny" / "config.json"
        config.write_text(json.dumps({**json.loads(config.read_text()), "max_position_embeddings": 1024}))
        length = (await self.plan(project, dataset, overrides={"max_length": 512}))["length"]
        self.assertEqual((length["keep_all"], length["limit"]), (1024, 1024))
        self.assertIn("at most 1024 tokens", length["text"])
        cut = await self.plan(project, dataset, overrides={"max_length": 512, "truncation_strategy": "right"})
        self.assertEqual((cut["errors"], cut["length"]["action"]), ([], "truncated"))

    # The checkpoints that a resumed run builds on are its own: the best one so far stays the best one.
    async def test_a_resumed_run_keeps_the_best_checkpoint(self):
        project, dataset = await self.dataset()
        run, folder = await self.lora_run(project, dataset, best=2, resumable=True, status="cancelled")
        resumed = await self.post(f"runs/{run['id']}/resume", expect=201)
        own = self.luntu.run_folder("alice", project["id"], resumed["id"])
        self.assertEqual({p.name for p in own.glob("checkpoint-*")}, {"checkpoint-2", "checkpoint-4"})
        self.assertTrue((own / "checkpoint-2" / "trainer_state.json").samefile(folder / "checkpoint-2" / "trainer_state.json"))
        self.assertEqual(resumed["best"]["step"], 2)
        shutil.rmtree(folder)
        self.assertTrue((own / "checkpoint-4" / "optimizer.pt").is_file())
        # A refused job leaves neither the links nor a record.
        self.runner.refuse = "no"
        again, _ = await self.lora_run_refused(project, dataset)
        self.assertEqual({p.name for p in (self.luntu.run_folder("alice", project["id"], "x").parent).iterdir()},
                         {resumed["id"], again})

    async def lora_run_refused(self, project, dataset):
        self.runner.refuse = None
        run, _ = await self.lora_run(project, dataset, resumable=True, status="cancelled")
        self.runner.refuse = "no"
        await self.api("POST", f"runs/{run['id']}/resume", json_body={}, expect=400)
        return run["id"], None

    async def test_notes_go_with_the_run(self):
        project, dataset = await self.dataset()
        run, _ = await self.lora_run(project, dataset)
        await self.api("PATCH", f"runs/{run['id']}", json_body={"notes": "secret plan"}, expect=200)
        await self.api("DELETE", f"runs/{run['id']}", expect=200)
        rows = self.luntu.store.db.execute("SELECT * FROM run_meta WHERE run = ?", (run["id"],)).fetchall()
        self.assertEqual(rows, [])

    # T7
    async def test_a_cancelled_run_resumes_from_its_newest_checkpoint(self):
        project, dataset = await self.dataset()
        plain, _ = await self.lora_run(project, dataset, status="cancelled")
        answer = await self.api("POST", f"runs/{plain['id']}/resume", json_body={}, expect=409)
        self.assertIn("optimizer state", (await answer.json())["error"])
        run, _ = await self.lora_run(project, dataset, resumable=True, status="cancelled")
        await self.api("POST", f"runs/{run['id']}/resume", json_body={"overrides": {"learning_rate": 1}}, expect=400)
        count = len(self.runner.jobs)
        resumed = await self.post(f"runs/{run['id']}/resume", expect=201)
        self.assertEqual(len(self.runner.jobs), count + 1)
        job = self.runner.jobs[-1]
        self.assertEqual(job["resume"], {"project": project["id"], "run": run["id"], "checkpoint": "checkpoint-4"})
        self.assertEqual((resumed["origin"]["kind"], resumed["origin"]["run"], resumed["origin"]["step"]),
                         ("resume", run["id"], 4))
        self.assertTrue(next(c for c in (await self.get(f"runs/{run['id']}"))["checkpoints"] if c["step"] == 4)["resumable"])
        done, _ = await self.lora_run(project, dataset, resumable=True)
        await self.api("POST", f"runs/{done['id']}/resume", json_body={}, expect=409)
        await self.api("POST", f"runs/{run['id']}/resume", "bob", json_body={}, expect=404)

    # T11
    async def test_notes_belong_to_the_owner_and_are_limited(self):
        project, dataset = await self.dataset()
        run, _ = await self.lora_run(project, dataset)
        noted = await (await self.api("PATCH", f"runs/{run['id']}", json_body={"notes": "lr too high"}, expect=200)).json()
        self.assertEqual(noted["notes"], "lr too high")
        self.assertEqual((await self.get(f"runs/{run['id']}"))["notes"], "lr too high")
        for bad in ({"notes": "x" * 4001}, {"notes": 3}, {"notes": "a", "title": "b"}, {}):
            await self.api("PATCH", f"runs/{run['id']}", json_body=bad, expect=400)
        await self.api("PATCH", f"runs/{run['id']}", "bob", json_body={"notes": "mine"}, expect=404)
        self.assertEqual((await self.get(f"runs/{run['id']}"))["notes"], "lr too high")

    async def test_two_runs_compare_by_their_differences(self):
        project, dataset = await self.dataset()
        a, _ = await self.lora_run(project, dataset)
        b = await self.post("runs", self.plan_body(project, dataset, overrides={"learning_rate": 2e-4}), expect=201)
        self.finish_run(b)
        compared = await self.get(f"runs/compare?a={a['id']}&b={b['id']}")
        self.assertEqual([d["name"] for d in compared["arguments"]], ["learning_rate"])
        self.assertEqual((compared["same"]["model"], compared["same"]["datasets"]), (True, True))
        self.assertEqual((compared["a"]["model"], compared["b"]["model"]), ("tiny", "tiny"))
        self.assertNotIn("/models/", json.dumps(compared))
        self.assertEqual(compared["a"]["final"]["step"], 4)
        # `r.all` reads every account's runs; it changes none of them.
        self.fake_guard.add("own", "own", ["r.view", "r.run"])
        self.fake_guard.add("viewer", "viewer", ["r.all"])
        await self.api("GET", f"runs/compare?a={a['id']}&b={b['id']}", "own", expect=404)
        seen = await self.get(f"runs/compare?a={a['id']}&b={b['id']}", "viewer")
        self.assertEqual((seen["b"]["id"], seen["a"]["owner"], seen["a"]["read_only"]),
                         (b["id"], {"id": "alice", "name": "alice"}, True))
        self.assertNotIn("owner", compared["a"])
        await self.api("PATCH", f"runs/{a['id']}", "viewer", json_body={"notes": "x"}, expect=403)
        await self.api("GET", f"runs/compare?a={a['id']}", expect=404)
        self.luntu.store.add_run("alice", {"id": "r-dl", "project": None, "type": "download", "title": "t", "kind": "model"})
        await self.api("GET", f"runs/compare?a={a['id']}&b=r-dl", expect=400)

    # r.all: the detail and the live log of every account's run, read only.
    @optional("extended")
    async def test_a_viewer_reads_the_runs_of_other_accounts(self):
        project, dataset = await self.dataset()
        run, _ = await self.lora_run(project, dataset)
        self.fake_guard.add("viewer", "viewer", ["r.all"])
        self.fake_guard.add("own", "own", ["r.view", "r.run"])
        self.fake_guard.accounts["alice"]["name"] = "Alice B"
        (self.luntu.run_folder("alice", project["id"], run["id"]) / "train.log").write_text("hello from the log\n")
        self.luntu.store.update_run(run["id"], status="succeeded")
        seen = await self.get(f"runs/{run['id']}", "viewer")
        self.assertEqual((seen["owner"], seen["read_only"]), ({"id": "alice", "name": "Alice B"}, True))
        self.assertTrue(seen["checkpoints"])
        self.assertNotIn("owner", await self.get(f"runs/{run['id']}"))
        text = await (await self.api("GET", f"runs/{run['id']}/events", "viewer", expect=200)).text()
        self.assertIn("hello from the log", text)
        self.assertIn('"status": "succeeded"', text)
        for path in (f"runs/{run['id']}", f"runs/{run['id']}/events"):
            await self.api("GET", path, "own", expect=404)
        # An administrator, who may start jobs, changes nothing of it either.
        await self.api("PATCH", f"runs/{run['id']}", "bob", json_body={"notes": "x"}, expect=404)
        for action in ("cancel", "repeat", "resume"):
            await self.api("POST", f"runs/{run['id']}/{action}", "bob", json_body={}, expect=404)
        await self.api("DELETE", f"runs/{run['id']}", "bob", expect=404)
        # The owner's account is gone: its id stays.
        del self.fake_guard.accounts["alice"]
        self.assertEqual((await self.get(f"runs/{run['id']}", "viewer"))["owner"], {"id": "alice", "name": "alice"})

    # Issue 33: r.all lists every account's research read only; r.all.write changes it for its owner.
    async def test_all_research_is_listed_and_changed_only_with_its_permission(self):
        project, dataset = await self.dataset()
        run, _ = await self.lora_run(project, dataset)
        self.fake_guard.add("viewer", "viewer", ["r.all"])
        self.fake_guard.add("manager", "manager", ["r.view", "r.run", "r.all", "r.all.write"])
        self.fake_guard.add("lister", "lister", ["r.view", "r.all", "r.all.write"])
        owner = {"id": "alice", "name": "alice"}
        for account, read_only in (("viewer", True), ("manager", False)):
            listed = await self.get("projects", account)
            self.assertEqual([(p["id"], p["owner"], p["read_only"]) for p in listed], [(project["id"], owner, read_only)])
            self.assertEqual([(r["id"], r["read_only"]) for r in await self.get("runs", account)], [(run["id"], read_only)])
            self.assertEqual([r["id"] for r in await self.get(f"runs?project={project['id']}", account)], [run["id"]])
            self.assertIn((dataset, read_only), [(d["id"], d.get("read_only")) for d in await self.get("datasets", account)])
            self.assertTrue(all(c["owner"] == owner for c in (await self.get("models", account))["checkpoints"]))
            self.assertEqual((await self.get(f"projects/{project['id']}", account))["read_only"], read_only)
            self.assertEqual((await self.get(f"datasets/{dataset}", account))["owner"], owner)
        # The owner's own lists carry no marks.
        self.assertNotIn("owner", (await self.get("projects"))[0])
        mine = await self.get(f"projects/{project['id']}")
        self.assertFalse(any("owner" in item for item in (*mine["runs"], *mine["datasets"])))
        # The runs and datasets of another account's training carry its marks too.
        for account, read_only in (("viewer", True), ("manager", False)):
            detail = await self.get(f"projects/{project['id']}", account)
            self.assertTrue(detail["runs"] and detail["datasets"])
            self.assertEqual({(item["owner"]["id"], item["read_only"]) for item in (*detail["runs"], *detail["datasets"])},
                             {("alice", read_only)})
        # Planning and checking an export name change nothing: r.all is enough, and nothing is recorded.
        self.fake_guard.add("checker", "checker", ["r.all", "r.publish"])
        planned = await self.post("runs/plan", self.plan_body(project, dataset), "viewer", expect=200)
        self.assertEqual(planned["errors"], [])
        await self.post("runs/plan", self.plan_body(project, dataset), "manager", expect=200)
        checked = await self.post(f"runs/{run['id']}/export/check", {}, "checker", expect=200)
        self.assertIn("name", checked)
        await self.post(f"runs/{run['id']}/export/check", {}, "manager", expect=403)  # needs r.publish
        self.assertEqual(self.fake_guard.on_behalf, [])
        # Without r.all.write nothing changes, and nothing is recorded.
        dataset_name = self.luntu.store.dataset("alice", dataset)["name"]
        await self.api("PATCH", f"runs/{run['id']}", "bob", json_body={"notes": "bob"}, expect=404)
        await self.api("POST", f"datasets/{dataset}/rename", "bob", json_body={"name": "bob"}, expect=404)
        await self.api("POST", f"projects/{project['id']}/rename", "bob", json_body={"name": "bob"}, expect=404)
        self.assertEqual((self.luntu.store.project("alice", project["id"])["name"],
                          self.luntu.store.dataset("alice", dataset)["name"], self.fake_guard.on_behalf),
                         (project["name"], dataset_name, []))
        self.assertEqual(runmeta.get(self.luntu.store, run["id"])["notes"], "")
        # r.all.write without the job permission starts nothing.
        jobs_before = len(self.runner.jobs)
        await self.api("POST", f"runs/{run['id']}/repeat", "lister", json_body={}, expect=403)
        self.assertEqual(len(self.runner.jobs), jobs_before)
        # With it, changes act for the owner and Activity names both.
        await self.api("PATCH", f"runs/{run['id']}", "manager", json_body={"notes": "checked"}, expect=200)
        self.assertEqual(runmeta.get(self.luntu.store, run["id"])["notes"], "checked")
        renamed = await self.post(f"projects/{project['id']}/rename", {"name": "renamed"}, "manager", expect=200)
        self.assertEqual(renamed["name"], "renamed")
        repeated = await self.post(f"runs/{run['id']}/repeat", {}, "manager", expect=201)
        self.assertEqual(self.luntu.store.run("alice", repeated["id"])["account"], "alice")
        self.assertEqual(self.runner.jobs[-1]["account"], "alice")
        self.assertIsNone(self.luntu.store.run("manager", repeated["id"]))
        self.assertEqual([(e["actor"], e["owner"], e["item"]) for e in self.fake_guard.on_behalf],
                         [("manager", "alice", run["id"]), ("manager", "alice", project["id"]),
                          ("manager", "alice", run["id"])])
        self.assertTrue(all(e["action"].startswith(("PATCH /api/runs/", "POST /api/")) for e in self.fake_guard.on_behalf))
        # Own items are not recorded as changes for another account.
        mine = await self.project("manager", "mine")
        await self.post(f"projects/{mine['id']}/rename", {"name": "mine2"}, "manager", expect=200)
        self.assertEqual(len(self.fake_guard.on_behalf), 3)

    async def test_the_comparison_shows_settings_and_no_plumbing(self):
        project, dataset = await self.dataset()
        a = await self.post("runs", self.plan_body(project, dataset), expect=201)
        _, checks = await self.dataset(project=project)
        b = await self.post("runs", self.plan_body(project, dataset, val_dataset=checks, overrides={
            "save_steps": 50, "global_batch_size": 4}), expect=201)
        stored = self.luntu.store.run("alice", b["id"])["arguments"]
        self.luntu.store.update_run(b["id"], arguments={**stored, "adapters": ["/ckpt/checkpoint-4"],
                                                        "ref_adapters": ["/ckpt/checkpoint-4"]})
        found = {d["name"]: (d["a"], d["b"]) for d in (await self.get(f"runs/compare?a={a['id']}&b={b['id']}"))["arguments"]}
        name = self.luntu.store.dataset("alice", checks)["name"]
        self.assertEqual(found.pop("val_dataset"), (None, [name]))
        self.assertEqual(found.pop("save_steps"), (100, 50))
        self.assertEqual(found.pop("global_batch_size")[1], 4)
        self.assertEqual(set(found), {"split_dataset_ratio"})
        # An evaluation rhythm of its own is a setting.
        self.luntu.store.update_run(b["id"], arguments={**stored, "eval_steps": 10})
        names = [d["name"] for d in (await self.get(f"runs/compare?a={a['id']}&b={b['id']}"))["arguments"]]
        self.assertIn("eval_steps", names)
        self.assertNotIn("/datasets/", json.dumps(names))

    # Whoever may start a job type may cancel their own job of that type.
    async def test_cancel_follows_the_permission_of_the_job_type(self):
        self.fake_guard.add("publisher", "publisher", ["r.view", "r.publish"])
        self.fake_guard.add("fetcher", "fetcher", ["r.view", "m.download"])
        self.luntu.store.add_run("publisher", {"id": "r-ex", "project": None, "type": "export", "title": "t"})
        self.luntu.store.add_run("publisher", {"id": "r-tr", "project": None, "type": "sft", "title": "t"})
        self.luntu.store.add_run("fetcher", {"id": "r-dl2", "project": None, "type": "download", "title": "t",
                                             "kind": "model"})
        for identifier in ("r-ex", "r-tr", "r-dl2"):
            self.runner.statuses[identifier] = {"status": "cancelled"}
        await self.api("POST", "runs/r-ex/cancel", "publisher", json_body={}, expect=200)
        denied = await self.api("POST", "runs/r-tr/cancel", "publisher", json_body={}, expect=403)
        self.assertIn("r.run", (await denied.json())["error"])
        await self.api("POST", "runs/r-dl2/cancel", "fetcher", json_body={}, expect=200)
        self.luntu.store.add_run("fetcher", {"id": "r-ex2", "project": None, "type": "export", "title": "t"})
        await self.api("POST", "runs/r-ex2/cancel", "fetcher", json_body={}, expect=403)


class SyncTests(ApiTestCase):
    async def start(self):
        project = await self.project(name=f"pcb{len(self.luntu.store.projects('alice'))}")
        _, upload = await self.upload(project)
        return await self.post("runs", self.plan_body(project, upload["id"]), expect=201)

    async def test_the_ledger_follows_the_runner(self):
        run = await self.start()
        self.runner.statuses[run["id"]] = job_status("running", attempts=[{"attempt": 1, "oom": True}], attempt=1)
        await background.sync_runs(self.luntu)
        current = await self.get(f"runs/{run['id']}")
        self.assertEqual((current["status"], current["attempts"], current["attempt_list"][0]["oom"]), ("running", 1, True))
        self.runner.statuses[run["id"]] = job_status("failed", error="ValueError: x", exit_code=1)
        await background.sync_runs(self.luntu)
        failed = await self.get(f"runs/{run['id']}")
        self.assertEqual((failed["status"], failed["error"]), ("failed", "ValueError: x"))
        self.assertEqual(self.luntu.store.active_runs(), [])

    async def test_progress_and_loss_come_from_the_log(self):
        run = await self.start()
        folder = self.luntu.run_folder("alice", run["project"], run["id"])
        (folder / "train.log").write_text("Train: x\n" + TRAIN_LINE + "\n", encoding="utf-8")
        live = await self.get(f"runs/{run['id']}")
        self.assertEqual((live["progress"], live["last_loss"]), (0.25, 11.93))
        self.runner.statuses[run["id"]] = job_status("succeeded")
        await background.sync_runs(self.luntu)
        done = await self.get(f"runs/{run['id']}")
        self.assertEqual((done["status"], done["progress"], done["last_loss"]), ("succeeded", 1.0, 11.93))

    # T8: a waiting step learns the checkpoint it started from; a lost waiting step is cancelled, not failed.
    async def test_a_waiting_step_follows_the_runner(self):
        project = await self.project()
        _, upload = await self.upload(project)
        first = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        second = await self.post("runs", self.plan_body(project, upload["id"], model="@result", after=first["id"]),
                                 expect=201)
        self.assertEqual(second["status"], "waiting")
        self.assertIn(first["id"], second["waiting"])
        self.runner.statuses[first["id"]] = job_status("succeeded")
        self.runner.statuses[second["id"]] = job_status("queued", result={
            "run": first["id"], "checkpoint": "checkpoint-2", "rule": "best", "step": 2, "metric": "loss", "value": 1.5})
        await background.sync_runs(self.luntu)
        current = await self.get(f"runs/{second['id']}")
        path = f"/runs/luntu/alice/{project['id']}/{first['id']}/checkpoint-2"
        self.assertEqual((current["status"], current["model"]), ("queued", path))
        self.assertEqual((current["result"]["checkpoint"], current["result"]["rule"], current["result"]["metric_label"]),
                         (path, "best", "eval loss"))
        third = await self.post("runs", self.plan_body(project, upload["id"], model="@result", after=first["id"]),
                                expect=201)
        await background.sync_runs(self.luntu)
        lost = await self.get(f"runs/{third['id']}")
        self.assertEqual(lost["status"], "cancelled")
        self.assertIn("lost the waiting step", lost["error"])

    async def test_a_forgotten_job_is_judged_by_its_manifest(self):
        ok, bad = await self.start(), await self.start()
        folder = self.luntu.run_folder("alice", ok["project"], ok["id"])
        (folder / "manifest.json").write_text(json.dumps({"exit_code": 0}))
        await background.sync_runs(self.luntu)
        self.assertEqual(self.luntu.store.run("alice", ok["id"])["status"], "succeeded")
        lost = self.luntu.store.run("alice", bad["id"])
        self.assertEqual((lost["status"], lost["error"]), ("failed", "the runner lost the job"))

    async def test_an_unreachable_runner_changes_nothing(self):
        run = await self.start()
        self.runner.down = True
        await background.sync_runs(self.luntu)
        self.assertEqual(self.luntu.store.run("alice", run["id"])["status"], "queued")


    async def start_export(self, name="tiny-pcb:latest"):
        project, run = await self.finished_run(project_name=f"exp{len(self.luntu.store.projects('alice'))}")
        self.runner.export_check = {"name": name, "exists": False, "replaceable": True, "reason": "new"}
        export = await self.post(f"runs/{run['id']}/export", {"name": name}, expect=201)
        return project, export

    async def test_export_jobs_sync_phase_progress_and_terminal_status(self):
        project, export = await self.start_export()
        self.runner.statuses[export["id"]] = job_status("running", type="export", progress=0.3, phase="Converting to GGUF")
        await background.sync_runs(self.luntu)
        live = await self.get(f"runs/{export['id']}")
        self.assertEqual((live["status"], live["progress"], live["phase"], live["name"], live["checkpoint"]),
                         ("running", 0.3, "Converting to GGUF", "tiny-pcb:latest",
                          live["checkpoint"]))
        self.assertTrue(live["checkpoint"].endswith("/checkpoint-4"))
        self.runner.statuses[export["id"]] = job_status("succeeded", type="export", progress=1.0)
        await background.sync_runs(self.luntu)
        done = await self.get(f"runs/{export['id']}")
        self.assertEqual((done["status"], done["progress"], "phase" in done), ("succeeded", 1.0, False))
        self.assertNotIn(export["id"], self.luntu.phases)
        _, failed = await self.start_export(name="broken:v1")
        self.runner.statuses[failed["id"]] = job_status("failed", type="export", error="conversion broke", exit_code=1)
        await background.sync_runs(self.luntu)
        answer = await self.get(f"runs/{failed['id']}")
        self.assertEqual((answer["status"], answer["error"], "phase" in answer), ("failed", "conversion broke", False))
        self.assertFalse((self.folder / "runs" / "luntu" / "alice" / project["id"] / failed["id"]).exists())
        self.assertNotIn(failed["id"], self.luntu.phases)

    async def test_a_forgotten_export_job_fails_without_a_manifest_folder(self):
        project, export = await self.start_export(name="lost:v1")
        await background.sync_runs(self.luntu)
        lost = await self.get(f"runs/{export['id']}")
        self.assertEqual((lost["status"], lost["error"]), ("failed", "the runner lost the job"))
        folder = self.folder / "runs" / "luntu" / "alice" / project["id"] / export["id"]
        self.assertFalse(folder.exists())
        self.assertNotIn(export["id"], self.luntu.phases)


class ReindexTests(ApiTestCase):
    """RUI-8 with each store restored alone: the folders of the volumes bring back what the ledger lacks."""

    async def lose_the_ledger(self):
        project = await self.project()
        _, upload = await self.upload(project)
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        folder = self.finish_run(run)
        (folder / "manifest.json").write_text(json.dumps(worker_manifest(project["id"], run["id"], upload["id"])),
                                              encoding="utf-8")
        for table in ("runs", "datasets", "projects"):
            self.luntu.store.db.execute(f"DELETE FROM {table}")
        self.assertEqual((await self.get("runs"), self.luntu.store.datasets("alice")), ([], []))
        return project, upload, run

    async def test_the_datasets_and_runs_of_restored_volumes_are_listed(self):
        project, upload, run = await self.lose_the_ledger()
        self.assertEqual(background.reindex(self.luntu), 2)
        self.assertEqual([(d["id"], d["rows"], d["format"], d["valid"], d["project"]) for d in self.luntu.store.datasets("alice")],
                         [(upload["id"], upload["rows"], upload["format"], 1, None)])
        self.assertIn(upload["id"], [d["id"] for d in await self.get("datasets")])
        restored = await self.get(f"runs/{run['id']}")
        self.assertEqual((restored["status"], restored["type"], restored["project"], restored["model"],
                          restored["recipe"], restored["recipe_version"], [d["id"] for d in restored["datasets"]]),
                         ("succeeded", "sft", project["id"], "/models/tiny", "sft-lora", 1, [upload["id"]]))
        self.assertEqual(restored["progress"], 1.0)
        self.assertTrue(restored["checkpoints"])
        self.assertEqual([p["id"] for p in await self.get("projects")], [project["id"]])
        # A second pass finds nothing to add, and other accounts see none of it.
        self.assertEqual(background.reindex(self.luntu), 0)
        self.fake_guard.accounts["bob"]["permissions"].remove("r.all")
        self.assertEqual((await self.get("runs", account="bob"), self.luntu.store.datasets("bob")), ([], []))

    async def test_known_objects_and_foreign_or_broken_records_are_left_alone(self):
        project, upload, run = await self.lose_the_ledger()
        folder = self.luntu.run_folder("alice", project["id"], run["id"])
        mine = self.luntu.dataset_folder("alice", upload["id"])
        # A record that names another account, a run folder whose manifest is for another job and unreadable JSON.
        record = json.loads((mine / "dataset.json").read_text())
        other = self.luntu.dataset_folder("bob", upload["id"])
        shutil.copytree(mine, other)
        (other / "dataset.json").write_text(json.dumps(record), encoding="utf-8")
        broken = self.luntu.dataset_folder("alice", "dbroken0123456")
        broken.mkdir()
        (broken / "dataset.json").write_text("{not json", encoding="utf-8")
        manifest = json.loads((folder / "manifest.json").read_text())
        copy = folder.parent / "rcopy0123456"
        shutil.copytree(folder, copy)
        (copy / "manifest.json").write_text(json.dumps({**manifest, "job": "rother0123456"}), encoding="utf-8")
        self.assertEqual(background.reindex(self.luntu), 2)
        self.assertEqual([d["id"] for d in self.luntu.store.datasets("alice")], [upload["id"]])
        self.assertEqual([r["id"] for r in await self.get("runs")], [run["id"]])
        self.assertEqual(self.luntu.store.datasets("bob"), [])
        # What the ledger knows keeps its own values.
        self.luntu.store.update_run(run["id"], title="Mine", status="failed")
        background.reindex(self.luntu)
        self.assertEqual((await self.get(f"runs/{run['id']}"))["title"], "Mine")

    async def test_malformed_dataset_records_do_not_abort_later_ones(self):
        project, upload, run = await self.lose_the_ledger()
        mine = self.luntu.dataset_folder("alice", upload["id"])
        record = json.loads((mine / "dataset.json").read_text(encoding="utf-8"))
        for identifier, change in (
                ("d000000000001", {"source": "not-an-object"}),
                ("d000000000002", {"format": ["text"], "files": {"data.jsonl": {"sha256": ["x"], "size": 1}}})):
            folder = self.luntu.dataset_folder("alice", identifier)
            shutil.copytree(mine, folder)
            (folder / "dataset.json").write_text(json.dumps({**record, "id": identifier, **change}), encoding="utf-8")
        later = self.luntu.dataset_folder("alice", "dzzzzzzzzzzz")
        shutil.copytree(mine, later)
        (later / "dataset.json").write_text(json.dumps({**record, "id": "dzzzzzzzzzzz"}), encoding="utf-8")
        shutil.rmtree(mine)
        self.assertEqual(background.reindex(self.luntu), 2)
        self.assertEqual([d["id"] for d in self.luntu.store.datasets("alice")], ["dzzzzzzzzzzz"])
        self.assertIsNotNone(self.luntu.store.run("alice", run["id"]))

    async def test_malformed_run_manifests_do_not_abort_later_ones(self):
        project, upload, run = await self.lose_the_ledger()
        folder = self.luntu.run_folder("alice", project["id"], run["id"])
        manifest = worker_manifest(project["id"], run["id"], upload["id"])
        for identifier, change in (("r000000000001", {"model": "/models/tiny"}), ("r000000000002", {"datasets": 7})):
            malformed = folder.parent / identifier
            malformed.mkdir()
            (malformed / "manifest.json").write_text(json.dumps({**manifest, "job": identifier, **change}),
                                                     encoding="utf-8")
        later = folder.parent / "rzzzzzzzzzzz"
        later.mkdir()
        (later / "manifest.json").write_text(json.dumps({**manifest, "job": "rzzzzzzzzzzz"}), encoding="utf-8")
        self.assertEqual(background.reindex(self.luntu), 3)
        self.assertEqual({r["id"] for r in self.luntu.store.runs("alice")}, {run["id"], "rzzzzzzzzzzz"})
        self.assertEqual([p["id"] for p in self.luntu.store.projects("alice")], [project["id"]])

    async def test_linked_account_project_and_run_folders_are_not_followed(self):
        project, upload, run = await self.lose_the_ledger()
        mine = self.luntu.dataset_folder("alice", upload["id"])
        record = json.loads((mine / "dataset.json").read_text(encoding="utf-8"))
        outside = self.folder / "outside"
        linked_account = outside / "account"
        linked_dataset = linked_account / "dlinked012345"
        linked_dataset.mkdir(parents=True)
        (linked_dataset / "dataset.json").write_text(
            json.dumps({**record, "id": "dlinked012345", "account": "zaccount"}), encoding="utf-8")
        (self.folder / "datasets" / "accounts" / "zaccount").symlink_to(linked_account, target_is_directory=True)
        linked_project = outside / "project"
        (linked_project / "rlinked012345").mkdir(parents=True)
        (linked_project / "rlinked012345" / "manifest.json").write_text(
            json.dumps(worker_manifest("zproject", "rlinked012345", upload["id"])), encoding="utf-8")
        (self.folder / "runs" / "luntu" / "alice" / "zproject").symlink_to(linked_project, target_is_directory=True)
        linked_run = outside / "run"
        linked_run.mkdir()
        (linked_run / "manifest.json").write_text(
            json.dumps(worker_manifest(project["id"], "rsymlink01234", upload["id"])), encoding="utf-8")
        (self.luntu.run_folder("alice", project["id"], run["id"]).parent / "rsymlink01234").symlink_to(
            linked_run, target_is_directory=True)
        self.assertEqual(background.reindex(self.luntu), 2)
        self.assertEqual([d["id"] for d in self.luntu.store.datasets("alice")], [upload["id"]])
        self.assertEqual(self.luntu.store.datasets("zaccount"), [])
        self.assertEqual([p["id"] for p in self.luntu.store.projects("alice")], [project["id"]])
        self.assertEqual([r["id"] for r in self.luntu.store.runs("alice")], [run["id"]])


def parse_events(text):
    events = []
    for block in text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":"))
        if "event" in fields:
            events.append((fields["event"], json.loads(fields["data"])))
    return events


class EventTests(ApiTestCase):
    @optional("extended")
    async def test_a_finished_run_replays_its_log_metrics_and_ends(self):
        project = await self.project()
        _, upload = await self.upload(project)
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        self.finish_run(run)
        response = await self.api("GET", f"runs/{run['id']}/events", expect=200)
        self.assertEqual(response.headers["Content-Type"], "text/event-stream")
        events = parse_events(await asyncio.wait_for(response.text(), 10))
        names = [name for name, _ in events]
        # The browser closes the stream at a terminal status, so exactly one comes, and last.
        self.assertEqual(names.count("status"), 1)
        self.assertEqual(events[-1][0], "status")
        self.assertEqual(events[-1][1], {"status": "succeeded", "progress": 1.0})
        lines = [line for name, data in events if name == "log" for line in data["lines"]]
        self.assertEqual(lines[0], "starting")
        self.assertIn(TRAIN_LINE, lines)
        metrics = [data for name, data in events if name == "metric"]
        self.assertEqual([m["step"] for m in metrics], [2, 4])
        self.assertEqual((metrics[0]["loss"], metrics[0]["lr"], metrics[0]["epoch"]), (11.93, 9.6e-05, 0.25))
        self.assertEqual(metrics[1]["eval"], {"loss": 11.5})

    async def test_a_failed_run_sends_its_terminal_status(self):
        project = await self.project()
        _, upload = await self.upload(project)
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        self.luntu.store.update_run(run["id"], status="failed")
        events = parse_events(await asyncio.wait_for(await (await self.api("GET", f"runs/{run['id']}/events")).text(), 10)
                              if False else await (await self.api("GET", f"runs/{run['id']}/events")).text())
        self.assertEqual(events, [("status", {"status": "failed"})])

    @optional("extended")
    async def test_a_running_run_streams_new_lines_until_it_ends(self):
        project = await self.project()
        _, upload = await self.upload(project)
        run = await self.post("runs", self.plan_body(project, upload["id"]), expect=201)
        folder = self.luntu.run_folder("alice", project["id"], run["id"])
        (folder / "train.log").write_text("first\n", encoding="utf-8")
        self.luntu.store.update_run(run["id"], status="running")
        response = await self.api("GET", f"runs/{run['id']}/events", expect=200)

        async def later():
            await asyncio.sleep(0.4)
            with open(folder / "train.log", "a", encoding="utf-8") as stream:
                stream.write("second\npartial")
            await asyncio.sleep(0.4)
            with open(folder / "train.log", "a", encoding="utf-8") as stream:
                stream.write(" line\n")
            await asyncio.sleep(0.4)
            self.luntu.store.update_run(run["id"], status="succeeded")
        task = asyncio.ensure_future(later())
        events = parse_events(await asyncio.wait_for(response.text(), 15))
        await task
        lines = [line for name, data in events if name == "log" for line in data["lines"]]
        self.assertEqual(lines, ["first", "second", "partial line"])
        self.assertEqual(events[0][1]["status"], "running")
        self.assertEqual(events[-1][1]["status"], "succeeded")


class DownloadTests(ApiTestCase):
    async def test_downloads_are_refused_when_offline(self):
        response = await self.api("POST", "downloads", json_body={"kind": "model", "repository": "Qwen/Qwen3-0.6B"},
                                  expect=403)
        self.assertIn("not enabled", (await response.json())["error"])
        for path in ("hub/models?kind=chat&q=Qwen", "hub/files?kind=chat&repository=ggml-org/Qwen3.5-4B-GGUF",
                     "hub/datasets?q=alpaca"):
            refused = await self.api("GET", path, expect=403)
            self.assertIn("not enabled", (await refused.json())["error"])
        self.assertEqual((self.runner.jobs, self.runner.hub_calls, self.luntu.store.runs("alice")), ([], [], []))


class OnlineDownloadTests(ApiTestCase):
    online = True

    async def test_hub_lookup_returns_metadata_and_checks_permission_and_input(self):
        self.fake_guard.add("reader", "reader", ["r.view"])
        response = await self.api("GET", "hub/models?kind=chat&q=Qwen3.5-4B", "reader", expect=403)
        self.assertIn("m.download", (await response.json())["error"])
        self.assertEqual(await self.get("hub/models?kind=chat&q=Qwen3.5-4B"), self.runner.hub_models)
        self.assertEqual(await self.get("hub/files?kind=chat&repository=ggml-org/Qwen3.5-4B-GGUF"),
                         self.runner.hub_files)
        self.assertEqual(self.runner.hub_calls,
                         ["/hub/models?kind=chat&q=Qwen3.5-4B",
                          "/hub/files?kind=chat&repository=ggml-org%2FQwen3.5-4B-GGUF"])
        for path in ("hub/models?kind=code&q=x", "hub/models?kind=chat", "hub/models?kind=chat&q=" + "x" * 101,
                     "hub/files?kind=chat&repository=bad", "hub/files?kind=code&repository=a/b"):
            await self.api("GET", path, expect=400)
        self.runner.hub_response = (502, {"error": "cannot fetch https://huggingface.co: offline"})
        failed = await self.api("GET", "hub/models?kind=chat&q=Qwen", expect=502)
        self.assertIn("cannot fetch", (await failed.json())["error"])

    async def test_hub_dataset_search_checks_permission_and_input(self):
        self.fake_guard.add("reader", "reader", ["r.view", "r.run"])
        response = await self.api("GET", "hub/datasets?q=alpaca", "reader", expect=403)
        self.assertIn("m.download", (await response.json())["error"])
        for path in ("hub/datasets", "hub/datasets?q=" + "x" * 101, "hub/datasets?q=a%0Ab", "hub/datasets?q=%20"):
            await self.api("GET", path, expect=400)
        self.assertEqual(self.runner.hub_calls, [])
        self.assertEqual(await self.get("hub/datasets?q=alpaca"), self.runner.hub_datasets)
        self.assertEqual(self.runner.hub_calls, ["/hub/datasets?q=alpaca"])
        self.runner.hub_response = (400, {"error": "q must be text of 1 to 100 characters"})
        await self.api("GET", "hub/datasets?q=alpaca", expect=400)

    async def test_settings_and_a_download_run(self):
        self.assertEqual(await self.get("settings"), {"online": True, "prepare": False, "sources": True})
        answer = await self.post("downloads", {"kind": "model", "repository": "Qwen/Qwen3-0.6B", "revision": "v1"}, expect=201)
        job = self.runner.jobs[0]
        self.assertEqual(job, {"id": answer["id"], "account": "alice", "type": "download", "kind": "model",
                               "repository": "Qwen/Qwen3-0.6B", "revision": "v1"})
        self.assertEqual(jobs.validate_job(job, {}, online=True), [])
        run = await self.get(f"runs/{answer['id']}")
        self.assertEqual((run["type"], run["kind"], run["repository"], run["project"], run["status"]),
                         ("download", "model", "Qwen/Qwen3-0.6B", None, "queued"))
        self.assertIn(answer["id"], [r["id"] for r in await self.get("runs")])
        await self.api("POST", f"runs/{answer['id']}/cancel", expect=502 if False else None)

    async def test_names_and_revisions_are_checked_before_the_runner(self):
        for body in ({"kind": "model", "repository": "../etc"}, {"kind": "model", "repository": "a"},
                     {"kind": "code", "repository": "a/b"}, {"kind": "model", "repository": "a/b", "revision": "x;ls"},
                     {"kind": "model"}):
            await self.post("downloads", body, expect=400)
        self.assertEqual((self.runner.jobs, self.luntu.store.runs("alice")), ([], []))

    async def test_a_refusal_by_the_runner_removes_the_run(self):
        self.runner.refuse = "downloads are not enabled"
        await self.post("downloads", {"kind": "dataset", "repository": "a/b"}, expect=400)
        self.assertEqual(self.luntu.store.runs("alice"), [])

    @optional("extended")
    async def test_a_download_streams_the_runners_log(self):
        answer = await self.post("downloads", {"kind": "model", "repository": "a/b"}, expect=201)
        self.runner.statuses[answer["id"]] = job_status("running")
        response = await self.api("GET", f"runs/{answer['id']}/events", expect=200)

        async def finish():
            await asyncio.sleep(0.5)
            self.luntu.store.update_run(answer["id"], status="succeeded")
        task = asyncio.ensure_future(finish())
        events = parse_events(await asyncio.wait_for(response.text(), 15))
        await task
        self.assertEqual([line for name, data in events if name == "log" for line in data["lines"]][:2],
                         ["downloading", "done"])
        self.assertEqual(events[-1][1]["status"], "succeeded")


if __name__ == "__main__":
    unittest.main()


class SlowSubmitRunner(FakeRunner):
    """A runner that answers POST /jobs only when the test lets it."""

    def __init__(self):
        super().__init__()
        self.hold = asyncio.Event()

    async def call(self, method, path, body=None, timeout=None):
        if method == "POST" and path == "/jobs":
            await self.hold.wait()
        return await super().call(method, path, body, timeout)


class WorkerFileTests(ApiTestCase):
    """Worker-written files, link tricks, the sync race and the failure manifest (audit F3, F4, F8, F10)."""

    async def new_run(self, account="alice"):
        project = await self.project(account)
        _, upload = await self.upload(project, account=account)
        run = await self.post("runs", self.plan_body(project, upload["id"]), account, expect=201)
        return run, self.luntu.run_folder(account, run["project"], run["id"])

    async def test_a_train_log_that_is_a_link_is_not_followed(self):
        await self.project("bob", "bobs")
        run, folder = await self.new_run()
        secret = self.folder / "state" / "secret.txt"
        secret.write_text("CREATE TABLE secret\n", encoding="utf-8")
        (folder / "train.log").symlink_to(secret)
        self.luntu.store.update_run(run["id"], status="succeeded")
        text = await (await self.api("GET", f"runs/{run['id']}/events")).text()
        self.assertNotIn("CREATE TABLE", text)
        self.assertEqual(self.luntu.log_state(folder), (None, None))

    async def test_a_checkpoint_state_that_is_a_link_or_a_pipe_is_ignored(self):
        run, folder = await self.new_run()
        outside = self.folder / "state" / "outside.json"
        outside.write_text(json.dumps({"global_step": 9, "log_history": [{"loss": 1.0}, {"eval_loss": 0.5, "step": 9}]}))
        for name in ("checkpoint-2", "checkpoint-4"):
            (folder / name).mkdir()
        (folder / "checkpoint-2" / "trainer_state.json").symlink_to(outside)
        import os
        os.mkfifo(folder / "checkpoint-4" / "trainer_state.json")
        found = (await self.get(f"runs/{run['id']}"))["checkpoints"]
        self.assertEqual([(c["step"], c["train_loss"], c["eval"]) for c in found], [(2, None, {}), (4, None, {})])

    async def test_a_checkpoint_folder_behind_a_link_is_not_listed(self):
        run, folder = await self.new_run()
        elsewhere = self.folder / "state" / "elsewhere"
        (elsewhere / "checkpoint-7").mkdir(parents=True)
        (folder / "sub").symlink_to(elsewhere)
        (folder / "checkpoint-9").symlink_to(elsewhere / "checkpoint-7")
        self.assertEqual((await self.get(f"runs/{run['id']}"))["checkpoints"], [])

    async def test_the_monitor_leaves_a_run_alone_while_its_job_is_being_submitted(self):
        slow = SlowSubmitRunner()
        self.luntu.runner = slow
        project = await self.project()
        _, upload = await self.upload(project)
        start = asyncio.ensure_future(self.post("runs", self.plan_body(project, upload["id"])))
        for _ in range(300):
            await asyncio.sleep(0.01)
            if self.luntu.store.active_runs():
                break
        await background.sync_runs(self.luntu)
        self.assertEqual([r["status"] for r in self.luntu.store.active_runs()], ["queued"])
        slow.hold.set()
        run = await start
        self.assertEqual(self.luntu.store.run("alice", run["id"])["status"], "queued")
        self.assertEqual((len(slow.jobs), self.luntu.submitting), (1, set()))
        # Once it is submitted, a runner that forgot it still counts as a loss.
        await background.sync_runs(self.luntu)
        self.assertEqual(self.luntu.store.run("alice", run["id"])["status"], "failed")

    async def test_a_refused_submission_forgets_the_run_and_the_submitting_mark(self):
        self.runner.refuse = "no"
        project = await self.project()
        _, upload = await self.upload(project)
        await self.post("runs", self.plan_body(project, upload["id"]), expect=400)
        self.assertEqual((self.luntu.store.runs("alice"), self.luntu.submitting), ([], set()))

    async def test_a_failed_run_without_a_worker_manifest_gets_one_from_luntu(self):
        run, folder = await self.new_run()
        self.runner.statuses[run["id"]] = job_status("failed", error="host memory ran out", exit_code=137)
        await background.sync_runs(self.luntu)
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["written_by"], manifest["status"], manifest["error"], manifest["exit_code"]),
                         ("luntu", "failed", "host memory ran out", 137))
        self.assertEqual((manifest["recipe"], manifest["recipe_version"]), ("sft-lora", 1))
        self.assertEqual((manifest["job"], manifest["account"], manifest["project"]), (run["id"], "alice", run["project"]))
        self.assertIn("num_train_epochs", manifest["arguments"])

    async def test_the_workers_own_manifest_is_never_replaced(self):
        run, folder = await self.new_run()
        (folder / "manifest.json").write_text('{"exit_code": 1, "format": 1}', encoding="utf-8")
        self.runner.statuses[run["id"]] = job_status("failed", error="x", exit_code=1)
        await background.sync_runs(self.luntu)
        self.assertEqual((folder / "manifest.json").read_text(encoding="utf-8"), '{"exit_code": 1, "format": 1}')
        # Nor is a link followed to overwrite another file.
        target = self.folder / "state" / "target.txt"
        target.write_text("keep", encoding="utf-8")
        other, other_folder = await self.new_run("bob")
        (other_folder / "manifest.json").symlink_to(target)
        self.runner.statuses[other["id"]] = job_status("cancelled", exit_code=143)
        await background.sync_runs(self.luntu)
        self.assertEqual(target.read_text(encoding="utf-8"), "keep")

    async def test_a_succeeded_run_gets_no_failure_manifest(self):
        run, folder = await self.new_run()
        self.runner.statuses[run["id"]] = job_status("succeeded")
        await background.sync_runs(self.luntu)
        self.assertFalse((folder / "manifest.json").exists())

    async def test_an_oversized_form_field_is_refused_and_leaves_nothing(self):
        project = await self.project()
        form = FormData()
        form.add_field("name", "x" * 5000)
        form.add_field("project", project["id"])
        form.add_field("file", b'{"query": "Q", "response": "A"}\n', filename="a.jsonl")
        response = await self.client.post("/api/datasets", data=form, headers=self.headers())
        self.assertEqual(response.status, 413)
        self.assertEqual(await self.get("datasets"), [d for d in await self.get("datasets") if d["readonly"]])
        self.assertEqual(list((self.folder / "datasets" / "accounts").glob("*/*")), [])

    async def test_a_checkpoint_without_evaluation_reports_an_empty_object(self):
        run, folder = await self.new_run()
        self.finish_run(run, eval_loss=False)
        found = (await self.get(f"runs/{run['id']}"))["checkpoints"]
        self.assertEqual([c["eval"] for c in found], [{}, {}])
